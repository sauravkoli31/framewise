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

from framewise.contracts.enums import ClusterStatus
from framewise.db.models import Face, FaceCluster, FaceConstraint, Person, PersonReference
from framewise.faces import cluster_config as cfg
from framewise.faces.core import complete_linkage_groups
from framewise.faces.medoids import person_representatives
# Snapshot/undo plumbing reused from review.py (kept there deliberately; see spec
# §10 "Deferred" — not promoted to a separate module to keep this change focused).
from framewise.faces.review import _log, _snapshot_clusters, _snapshot_faces

log = logging.getLogger(__name__)


def _confirmed_person_ids(session: Session) -> set[int]:
    named = set(session.scalars(
        select(FaceCluster.person_id)
        .where(FaceCluster.status == ClusterStatus.NAMED.value, FaceCluster.person_id.is_not(None))))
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
    # A gone person may own PersonReference rows (attach_reference allows
    # cluster_ids=[], so a reference-only person has no confirmed clusters and can
    # be selected as a loser). person_references.person_id is an FK with no
    # ondelete, so deleting such a person under foreign_keys=ON/RESTRICT raises
    # IntegrityError and rolls back the whole recluster txn. Re-home the reference
    # onto the survivor: a merge means it belongs to the merged identity (refs feed
    # suggestions only, never auto-assign). Snapshotted so undo restores the owner.
    gone_refs = list(session.scalars(
        select(PersonReference).where(PersonReference.person_id.in_(gone_pids))))
    snap = {
        "kind": "auto_merge",
        "faces": _snapshot_faces(faces),
        "clusters": _snapshot_clusters(gone_clusters),
        "created_person_id": None,
        "removed_persons": [{"id": p.id, "name": p.name, "cover_face_id": p.cover_face_id,
                             "created_at": p.created_at.isoformat() if p.created_at else None}
                            for p in gone_persons if p is not None],
        # undo restores each reference to its prior owner (a removed person,
        # recreated first in undo()); reuses review.undo's generic reference plumbing.
        "reference_ids": [r.id for r in gone_refs],
        "reference_prev_person": [[r.id, r.person_id] for r in gone_refs],
    }
    for f in faces:
        f.person_id = survivor_pid          # keep cluster_id; do NOT lock
    for c in gone_clusters:
        c.person_id = survivor_pid
        c.version += 1                      # supersede concurrent reviewers (undo restores)
    for r in gone_refs:
        r.person_id = survivor_pid          # re-home reference onto the merged identity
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

    # person-person max-rep similarity matrix. One matmul of each person's reps
    # against the stacked rep matrix + a per-person segment max — O(P) numpy
    # calls instead of the former O(P^2) per-pair Python loop (this runs under
    # the recluster advisory lock, so wall-clock here serializes all workers).
    n = len(pids)
    rep_mat = np.concatenate([reps[p] for p in pids], axis=0)   # (sum_k, DIM)
    counts = np.array([len(reps[p]) for p in pids])
    starts = np.concatenate(([0], np.cumsum(counts)[:-1]))      # segment offsets
    S = np.empty((n, n), dtype=np.float32)
    for i in range(n):
        best_per_rep = (reps[pids[i]] @ rep_mat.T).max(axis=0)  # (sum_k,)
        S[i] = np.maximum.reduceat(best_per_rep, starts)        # max per person
    np.fill_diagonal(S, 0.0)   # self-similarity is never read; keep prior zeros

    groups = complete_linkage_groups(
        S, threshold=merge_threshold,
        confirmed=frozenset(idx[p] for p in confirmed if p in idx),
        blocked={frozenset(idx[p] for p in pair) for pair in blocked
                 if all(p in idx for p in pair)})

    merged_groups, persons_removed = 0, 0
    for grp in groups:
        members = sorted(pids[i] for i in grp)
        conf = [m for m in members if m in confirmed]
        survivor = conf[0] if conf else members[0]
        gone = [m for m in members if m != survivor]
        _apply_merge(session, survivor, gone)
        merged_groups += 1
        persons_removed += len(gone)
    session.flush()
    return {"merged_groups": merged_groups, "persons_removed": persons_removed}
