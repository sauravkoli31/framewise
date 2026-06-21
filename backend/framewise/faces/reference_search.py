"""Pure (NumPy-only) scoring for library-wide reference search. Cosine == dot."""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
from framewise.faces.reference import tier_for_score

@dataclass
class VideoMatch:
    video_id: int; score: float; tier: str; face_count: int

def best_scores(query_vecs: np.ndarray, face_vecs: np.ndarray) -> np.ndarray:
    if face_vecs.size == 0:
        return np.zeros((0,), np.float32)
    return (face_vecs @ query_vecs.T).max(axis=1).astype(np.float32)

def fold_video_scores(video_ids: np.ndarray, scores: np.ndarray) -> dict[int, tuple[float, int]]:
    if video_ids.size == 0:
        return {}
    uniq, inv = np.unique(video_ids, return_inverse=True)
    maxes = np.full(uniq.shape, -np.inf, dtype=np.float32)
    np.maximum.at(maxes, inv, scores.astype(np.float32))
    counts = np.zeros(uniq.shape, dtype=np.int64)
    np.add.at(counts, inv, 1)
    return {int(v): (float(maxes[i]), int(counts[i])) for i, v in enumerate(uniq.tolist())}

def rank_video_matches(folded: dict[int, tuple[float, int]], floor: float, top_k: int) -> list[VideoMatch]:
    rows = [VideoMatch(vid, float(score), tier_for_score(score), count)
            for vid, (score, count) in folded.items() if score >= floor]
    rows.sort(key=lambda m: (-m.score, m.video_id))
    return rows[:top_k]
