import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import DIM, unpack_embedding
from framewise.db.models import Face


def load_face_matrix(session: Session, *where) -> tuple[list[int], np.ndarray]:
    """Load (face_id, embedding) for faces matching the WHERE clauses (and having
    an embedding). Returns (ids, matrix) where matrix is (N, DIM) float32; rows
    are already L2-normalized (stored that way)."""
    stmt = select(Face.id, Face.embedding).where(Face.embedding.is_not(None), *where).order_by(Face.id)
    rows = session.execute(stmt).all()
    if not rows:
        return [], np.zeros((0, DIM), dtype=np.float32)
    ids = [r[0] for r in rows]
    mat = np.stack([unpack_embedding(r[1]) for r in rows]).astype(np.float32)
    return ids, mat


def load_face_matrix_with_video(
    session: Session, *where
) -> tuple[list[int], list[int], np.ndarray]:
    """Like load_face_matrix, but also returns each face's video_id: returns
    (ids, video_ids, matrix), parallel by row (ordered by Face.id). Used by the
    two-stage recluster, whose intra-video stage groups faces by source video."""
    stmt = (
        select(Face.id, Face.video_id, Face.embedding)
        .where(Face.embedding.is_not(None), *where)
        .order_by(Face.id)
    )
    rows = session.execute(stmt).all()
    if not rows:
        return [], [], np.zeros((0, DIM), dtype=np.float32)
    ids = [r[0] for r in rows]
    video_ids = [r[1] for r in rows]
    mat = np.stack([unpack_embedding(r[2]) for r in rows]).astype(np.float32)
    return ids, video_ids, mat


def cosine_to_refs(vec: np.ndarray, refs: np.ndarray) -> np.ndarray:
    """Cosine of a unit `vec` against each unit row of `refs` (M,DIM) -> (M,).
    Unit vectors => cosine == dot."""
    if refs.shape[0] == 0:
        return np.zeros((0,), dtype=np.float32)
    return refs @ vec
