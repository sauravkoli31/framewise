"""Pure cluster-ranking against a reference embedding.

No ML deps (no cv2, insightface, onnxruntime, sklearn) — importable from the
API process without the [ml] extra.

Score formula: medoid-max cosine = max over all medoid vectors of (medoid @ ref).
Since all embeddings are L2-normalised, cosine == dot product.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from framewise.faces.cluster_config import REF_FLOOR
from framewise.faces.reference import tier_for_score


@dataclass
class ClusterCand:
    """Lightweight candidate cluster ready for ranking.

    Built by ``reference_candidates.load_candidates``; kept pure so ranking
    tests need no DB.
    """
    cluster_id: int
    version: int
    size: int
    hero_sha: str | None
    sample_crops: list[str]
    video_count: int
    medoid_vecs: np.ndarray   # shape (M, 512), L2-normalised float32


@dataclass
class ClusterMatch:
    """Ranked result returned by ``rank_clusters_for_reference``."""
    cluster_id: int
    version: int
    score: float
    tier: str
    size: int
    hero_sha: str | None
    sample_crops: list[str]
    video_count: int


def rank_clusters_for_references(
    ref_vecs: np.ndarray,
    candidates: list[ClusterCand],
    top_k: int,
) -> list[ClusterMatch]:
    """Rank *candidates* against multiple reference embeddings *ref_vecs*.

    Args:
        ref_vecs:   L2-normalised (Q, 512) float32 matrix of reference embeddings
                    (one row per usable query vector).
        candidates: List of :class:`ClusterCand` objects (each carries its
                    medoid embedding matrix).
        top_k:      Maximum number of results to return.

    Returns:
        Up to *top_k* :class:`ClusterMatch` objects sorted by score descending,
        then by cluster_id ascending as a tiebreaker.
        Candidates scoring below ``REF_FLOOR`` are excluded.
    """
    out: list[ClusterMatch] = []
    for c in candidates:
        if c.medoid_vecs.size == 0:
            continue
        score = float((c.medoid_vecs @ ref_vecs.T).max())
        if score < REF_FLOOR:
            continue
        out.append(ClusterMatch(
            cluster_id=c.cluster_id,
            version=c.version,
            score=score,
            tier=tier_for_score(score),
            size=c.size,
            hero_sha=c.hero_sha,
            sample_crops=c.sample_crops,
            video_count=c.video_count,
        ))
    out.sort(key=lambda m: (-m.score, m.cluster_id))
    return out[:top_k]


def rank_clusters_for_reference(
    ref_vec: np.ndarray,
    candidates: list[ClusterCand],
    top_k: int,
) -> list[ClusterMatch]:
    """Rank *candidates* against a single unit reference embedding *ref_vec*.

    Thin wrapper around :func:`rank_clusters_for_references` for the
    single-query case.

    Args:
        ref_vec:    L2-normalised (512,) float32 embedding of the reference face.
        candidates: List of :class:`ClusterCand` objects (each carries its
                    medoid embedding matrix).
        top_k:      Maximum number of results to return.

    Returns:
        Up to *top_k* :class:`ClusterMatch` objects sorted by score descending.
        Candidates scoring below ``REF_FLOOR`` are excluded.
    """
    return rank_clusters_for_references(ref_vec[None, :], candidates, top_k)
