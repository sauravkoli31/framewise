import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import l2_normalize, unpack_embedding
from framewise.db.models import Face, FaceCluster, Person
from framewise.faces import cluster_config as cfg
from framewise.faces.core import rank_person_matches
from framewise.faces.identity import confirmed_person_ids_subq
from framewise.faces.medoids import person_representatives


def _confidence(score: float) -> str:
    """Map a cosine score to a display tier. Cosine 0.45 is the auto-assign line,
    so a raw percentage would read as misleadingly weak; we show a label instead."""
    if score >= cfg.ASSIGN_COS:
        return "strong"
    if score >= cfg.SUGGEST_LIKELY_COS:
        return "likely"
    return "possible"


def _cluster_centroid(session: Session, c: FaceCluster | None) -> np.ndarray | None:
    """The cluster's stored unit centroid, or a recomputed one from its quality-
    passing faces if the column is empty (legacy clusters). None if neither."""
    if c is None:
        return None
    if c.centroid is not None:
        return unpack_embedding(c.centroid)
    rows = session.execute(
        select(Face.embedding).where(Face.cluster_id == c.id,
                                     Face.embedding.is_not(None),
                                     Face.quality_flags == 0)).all()
    if not rows:
        return None
    mat = np.stack([unpack_embedding(b) for (b,) in rows])
    return l2_normalize(mat.mean(axis=0))


def cluster_suggestions(session: Session, cluster_ids: list[int], *,
                        top_k: int = cfg.SUGGEST_TOP_K,
                        floor: float = cfg.SUGGEST_COS) -> dict[int, list[dict]]:
    """For each cluster id, up to `top_k` ranked suggestions of which CONFIRMED
    person it likely is. Returns {cluster_id: [{person_id, name, score,
    confidence}, ...]} sorted by score desc. Reps + names are computed once.
    Provisional (unconfirmed) persons are never suggested."""
    if not cluster_ids:
        return {}
    confirmed = set(session.scalars(confirmed_person_ids_subq()).all())
    if not confirmed:
        return {cid: [] for cid in cluster_ids}
    reps = person_representatives(session, person_ids=confirmed, include_references=True)
    if not reps:
        return {cid: [] for cid in cluster_ids}
    pids = list(reps.keys())
    blocks = [reps[p] for p in pids]
    rep_mat = np.concatenate(blocks, axis=0)
    owner = np.concatenate([np.full(len(b), i) for i, b in enumerate(blocks)])
    names = dict(session.execute(
        select(Person.id, Person.name).where(Person.id.in_(pids))).all())
    clusters = {c.id: c for c in session.scalars(
        select(FaceCluster).where(FaceCluster.id.in_(cluster_ids)))}
    out: dict[int, list[dict]] = {}
    for cid in cluster_ids:
        centroid = _cluster_centroid(session, clusters.get(cid))
        if centroid is None:
            out[cid] = []
            continue
        ranked = rank_person_matches(centroid, rep_mat, owner, len(pids), top_k, floor)
        out[cid] = [{"person_id": pids[i], "name": names.get(pids[i], ""),
                     "score": round(s, 4), "confidence": _confidence(s)}
                    for i, s in ranked]
    return out
