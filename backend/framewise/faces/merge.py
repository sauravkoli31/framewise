# backend/framewise/faces/merge.py
"""Conservative, soft, reversible, COMPLETE-LINKAGE cross-person auto-merge.

Unifies one identity that landed in multiple provisional Persons (typically one
per video). Unlike review.merge_clusters it does NOT lock faces and does NOT mark
clusters 'named'. A set of persons merges only if EVERY pairwise person
similarity (max over KMeans-medoid reps) >= MERGE_COS (complete-linkage: no
single-linkage chaining), with <=1 user-confirmed person and no cross CANNOT-link.
Reversible via review.undo() (snapshot kind='auto_merge')."""
import logging

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.db.models import Face, FaceCluster, FaceConstraint, Person
from framewise.faces import cluster_config as cfg
from framewise.faces.medoids import person_representatives
# Snapshot/undo plumbing reused from review.py (kept there deliberately; see spec
# §10 "Deferred" — not promoted to a separate module to keep this change focused).
from framewise.faces.review import _log, _snapshot_clusters, _snapshot_faces

log = logging.getLogger(__name__)


def _confirmed_person_ids(session: Session) -> set[int]:
    named = set(session.scalars(
        select(FaceCluster.person_id)
        .where(FaceCluster.status == "named", FaceCluster.person_id.is_not(None))))
    locked = set(session.scalars(
        select(Face.person_id)
        .where(Face.locked == True, Face.person_id.is_not(None))))  # noqa: E712
    return named | locked


def _blocked_person_pairs(session: Session) -> set[frozenset]:
    rows = session.execute(
        select(FaceConstraint.face_a, FaceConstraint.face_b)
        .where(FaceConstraint.type == "CANNOT")).all()
    if not rows:
        return set()
    face_ids = {fid for pair in rows for fid in pair}
    pid_of = dict(session.execute(
        select(Face.id, Face.person_id).where(Face.id.in_(face_ids))).all())
    blocked = set()
    for a, b in rows:
        pa, pb = pid_of.get(a), pid_of.get(b)
        if pa is not None and pb is not None and pa != pb:
            blocked.add(frozenset((pa, pb)))
    return blocked


def _apply_merge(session: Session, survivor_pid: int, gone_pids: list[int]) -> None:
    """Reassign faces+clusters of gone_pids to survivor_pid (soft: no lock, status
    unchanged); bump moved cluster versions; delete emptied persons; log a
    reversible snapshot. Survivor centroid is intentionally NOT recomputed (spec
    §10.8): matching uses person_representatives recomputed from faces."""
    gone_persons = [session.get(Person, g) for g in gone_pids]
    gone_clusters = list(session.scalars(
        select(FaceCluster).where(FaceCluster.person_id.in_(gone_pids))))
    faces = list(session.scalars(select(Face).where(Face.person_id.in_(gone_pids))))
    snap = {
        "kind": "auto_merge",
        "faces": _snapshot_faces(faces),
        "clusters": _snapshot_clusters(gone_clusters),
        "created_person_id": None,
        "removed_persons": [{"id": p.id, "name": p.name, "cover_face_id": p.cover_face_id,
                             "created_at": p.created_at.isoformat() if p.created_at else None}
                            for p in gone_persons if p is not None],
    }
    for f in faces:
        f.person_id = survivor_pid          # keep cluster_id; do NOT lock
    for c in gone_clusters:
        c.person_id = survivor_pid
        c.version += 1                      # supersede concurrent reviewers (undo restores)
    _log(session, "auto_merge", snap)
    for p in gone_persons:
        if p is not None:
            session.delete(p)
    session.flush()


def auto_merge_persons(session: Session, *, merge_threshold: float = cfg.MERGE_COS,
                       rep_k: int = cfg.REP_K) -> dict:
    """Complete-linkage merge of persons whose EVERY pairwise max-rep cosine >=
    merge_threshold. Survivor = the (single allowed) confirmed person, else lowest
    id. Returns {'merged_groups', 'persons_removed'}."""
    reps = person_representatives(session, k=rep_k)
    pids = list(reps.keys())
    if len(pids) < 2:
        return {"merged_groups": 0, "persons_removed": 0}
    if len(pids) > cfg.MERGE_WARN_P:
        log.warning("auto_merge_persons: %d persons -> O(P^2) scan may be slow", len(pids))
    confirmed = _confirmed_person_ids(session)
    blocked = _blocked_person_pairs(session)
    idx = {p: i for i, p in enumerate(pids)}

    # person-person max-rep similarity matrix
    n = len(pids)
    S = np.zeros((n, n), dtype=np.float32)
    for i in range(n):
        for j in range(i + 1, n):
            sim = float(np.max(reps[pids[i]] @ reps[pids[j]].T))
            S[i, j] = S[j, i] = sim

    # candidate pairs above threshold (exclude two-confirmed / cannot-link), best first
    pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            a, b = pids[i], pids[j]
            if a in confirmed and b in confirmed:
                continue
            if frozenset((a, b)) in blocked:
                continue
            if S[i, j] >= merge_threshold:
                pairs.append((S[i, j], a, b))
    pairs.sort(key=lambda t: (-t[0], t[1], t[2]))

    member_set: dict[int, set] = {p: {p} for p in pids}     # shared set per group

    def can_merge(ga: set, gb: set) -> bool:
        if sum(1 for p in (ga | gb) if p in confirmed) > 1:
            return False
        for x in ga:
            for y in gb:
                if frozenset((x, y)) in blocked:
                    return False
                if S[idx[x], idx[y]] < merge_threshold:     # COMPLETE-linkage clique
                    return False
        return True

    for _sim, a, b in pairs:
        ga, gb = member_set[a], member_set[b]
        if ga is gb:
            continue
        if not can_merge(ga, gb):
            continue
        merged = ga | gb
        for p in merged:
            member_set[p] = merged

    seen, merged_groups, persons_removed = set(), 0, 0
    for p in pids:
        grp = member_set[p]
        key = frozenset(grp)
        if key in seen:
            continue
        seen.add(key)
        if len(grp) < 2:
            continue
        members = sorted(grp)
        conf = [m for m in members if m in confirmed]
        survivor = conf[0] if conf else members[0]
        gone = [m for m in members if m != survivor]
        _apply_merge(session, survivor, gone)
        merged_groups += 1
        persons_removed += len(gone)
    session.flush()
    return {"merged_groups": merged_groups, "persons_removed": persons_removed}
