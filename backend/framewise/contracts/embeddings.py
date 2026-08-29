import numpy as np

DIM = 512


def l2_normalize(vec: np.ndarray) -> np.ndarray:
    v = np.asarray(vec, dtype=np.float32)
    norm = np.linalg.norm(v)
    return v if norm == 0 else (v / norm).astype(np.float32)


def _validated_array(value) -> np.ndarray:
    array = np.asarray(value, dtype=np.float32)
    if array.shape != (DIM,):
        raise ValueError(f"expected ({DIM},), got {array.shape}")
    if not np.isfinite(array).all():
        raise ValueError("embedding values must be finite")
    return array


def embedding_vector(value) -> list[float]:
    """Validate and normalize an embedding for native pgvector storage."""
    array = _validated_array(value)
    norm = float(np.linalg.norm(array))
    if not np.isfinite(norm) or norm <= 0:
        raise ValueError("embedding must have a finite non-zero norm")
    return (array / norm).astype(np.float32).tolist()


def embedding_array(value) -> np.ndarray:
    """Return an owned float32 array for existing NumPy similarity code."""
    return _validated_array(value).copy()
