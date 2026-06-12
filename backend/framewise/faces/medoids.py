import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import l2_normalize, unpack_embedding
from framewise.db.models import Face
from framewise.faces.core import representatives


def person_medoids(session: Session) -> dict[int, np.ndarray]:
    """Per-person representative embedding = L2-normalized mean of that person's
    QUALITY-PASSING faces (low-quality faces never represent a person). Returns
    {person_id: unit vec(DIM)}."""
    rows = session.execute(
        select(Face.person_id, Face.embedding)
        .where(Face.person_id.is_not(None), Face.embedding.is_not(None),
               Face.quality_flags == 0)
    ).all()
    acc: dict[int, list[np.ndarray]] = {}
    for pid, blob in rows:
        acc.setdefault(pid, []).append(unpack_embedding(blob))
    return {pid: l2_normalize(np.mean(np.stack(vs), axis=0)) for pid, vs in acc.items()}


from framewise.faces import cluster_config as cfg


def person_representatives(session: Session, k: int = cfg.REP_K,
                          min_support: int = cfg.REP_MIN_SUPPORT) -> dict[int, np.ndarray]:
    """Up to `k` diverse unit representatives per person (KMeans-medoid over
    QUALITY-PASSING faces). Captures multi-modal appearance (glasses/lighting)
    without selecting outlier crops. Returns {person_id: (<=k, DIM) float32}."""
    rows = session.execute(
        select(Face.person_id, Face.embedding)
        .where(Face.person_id.is_not(None), Face.embedding.is_not(None),
               Face.quality_flags == 0)
        .order_by(Face.id)).all()
    acc: dict[int, list[np.ndarray]] = {}
    for pid, blob in rows:
        acc.setdefault(pid, []).append(unpack_embedding(blob))
    return {pid: representatives(np.stack(vs).astype(np.float32), k, min_support)
            for pid, vs in acc.items()}
