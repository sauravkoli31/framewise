import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import l2_normalize, unpack_embedding
from framewise.db.models import Face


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


from sklearn.cluster import KMeans

from framewise.faces import cluster_config as cfg


def _representatives(mat: np.ndarray, k: int, min_support: int) -> np.ndarray:
    """Up to k mode-representative unit vectors via KMeans-medoid. Each KMeans
    mode with >= min_support members contributes its MEDOID (member nearest the
    mode mean). Modes below support are dropped as likely noise. Returns real
    face embeddings (not synthetic centroids); deterministic (random_state=0)."""
    n = len(mat)
    if n <= k:
        return mat.copy()
    k_eff = min(k, int(np.unique(mat, axis=0).shape[0]))
    if k_eff < 2:
        center = l2_normalize(mat.mean(axis=0))
        return mat[int(np.argmax(mat @ center))].reshape(1, -1).copy()
    labels = KMeans(n_clusters=k_eff, random_state=0, n_init=10).fit(mat).labels_
    reps = []
    for c in range(k_eff):
        members = mat[labels == c]
        if len(members) < min_support:
            continue
        center = l2_normalize(members.mean(axis=0))
        reps.append(members[int(np.argmax(members @ center))])
    if not reps:                                  # all modes below support
        center = l2_normalize(mat.mean(axis=0))
        reps.append(mat[int(np.argmax(mat @ center))])
    return np.stack(reps).astype(np.float32)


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
    return {pid: _representatives(np.stack(vs).astype(np.float32), k, min_support)
            for pid, vs in acc.items()}
