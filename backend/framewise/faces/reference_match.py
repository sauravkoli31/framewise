"""Pure cluster-ranking against a reference embedding.

No ML deps (no cv2, insightface, onnxruntime, sklearn) — importable from the
API process without the [ml] extra.

Score formula: medoid-max cosine = max over all medoid vectors of (medoid @ ref).
Since all embeddings are L2-normalised, cosine == dot product.
"""
from __future__ import annotations

from dataclasses import dataclass, field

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


def rank_clusters_for_reference(
    ref_vec: np.ndarray,
    candidates: list[ClusterCand],
    top_k: int,
) -> list[ClusterMatch]:
    """Rank *candidates* against a unit reference embedding *ref_vec*.

    Args:
        ref_vec:    L2-normalised (512,) float32 embedding of the reference face.
        candidates: List of :class:`ClusterCand` objects (each carries its
                    medoid embedding matrix).
        top_k:      Maximum number of results to return.

    Returns:
        Up to *top_k* :class:`ClusterMatch` objects sorted by score descending.
        Candidates scoring below ``REF_FLOOR`` are excluded.
    """
    if not candidates:
        return []

    results: list[ClusterMatch] = []
    ref = ref_vec.astype(np.float32)

    for cand in candidates:
        if cand.medoid_vecs.shape[0] == 0:
            continue
        # medoid-max: highest cosine across all medoid vectors
        sims = cand.medoid_vecs @ ref          # (M,)
        score = float(np.max(sims))
        if score < REF_FLOOR:
            continue
        tier = tier_for_score(score)
        results.append(ClusterMatch(
            cluster_id=cand.cluster_id,
            version=cand.version,
            score=score,
            tier=tier,
            size=cand.size,
            hero_sha=cand.hero_sha,
            sample_crops=cand.sample_crops,
            video_count=cand.video_count,
        ))

    results.sort(key=lambda m: m.score, reverse=True)
    return results[:top_k]
