"""Bounded pgvector candidate retrieval with exact NumPy ordering."""
from __future__ import annotations

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import embedding_array
from framewise.db.models import Face
from framewise.faces.reference_search import best_scores

_ELIGIBLE = (
    Face.embedding.is_not(None),
    Face.quality_flags == 0,
    Face.ignored == False,  # noqa: E712
)


def shortlist_face_ids(
    session: Session,
    reference_vectors: np.ndarray,
    *,
    candidate_limit: int,
    cosine_floor: float,
) -> tuple[list[int], bool]:
    """Return a bounded, exactly ordered face shortlist.

    pgvector's cosine operator supplies an approximate HNSW candidate set for
    each reference. The union is then scored again with NumPy, so ordering and
    threshold behavior after retrieval remain identical to the existing search.
    """
    if candidate_limit < 1:
        raise ValueError("candidate_limit must be positive")
    refs = np.asarray(reference_vectors, dtype=np.float32)
    if refs.ndim != 2 or refs.shape[1] != 512:
        raise ValueError("reference_vectors must have shape (n, 512)")
    if refs.shape[0] == 0:
        return [], False

    candidate_ids: set[int] = set()
    truncated = False
    max_distance = 1.0 - cosine_floor
    for reference in refs:
        distance = Face.embedding.cosine_distance(reference.tolist())
        rows = session.execute(
            select(Face.id)
            .where(*_ELIGIBLE, distance <= max_distance)
            .order_by(distance, Face.id)
            .limit(candidate_limit + 1)
        ).scalars().all()
        if len(rows) > candidate_limit:
            truncated = True
        candidate_ids.update(int(face_id) for face_id in rows[:candidate_limit])

    if not candidate_ids:
        return [], truncated

    rows = session.execute(
        select(Face.id, Face.embedding).where(Face.id.in_(candidate_ids))
    ).all()
    vectors = np.stack([embedding_array(row.embedding) for row in rows]).astype(np.float32)
    scores = best_scores(refs, vectors)
    ranked = sorted(
        ((int(row.id), float(score)) for row, score in zip(rows, scores)),
        key=lambda item: (-item[1], item[0]),
    )
    if len(ranked) > candidate_limit:
        truncated = True
        ranked = ranked[:candidate_limit]
    return [face_id for face_id, _score in ranked], truncated
