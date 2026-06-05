import numpy as np

DIM = 512


def l2_normalize(vec: np.ndarray) -> np.ndarray:
    v = np.asarray(vec, dtype=np.float32)
    norm = np.linalg.norm(v)
    return v if norm == 0 else (v / norm).astype(np.float32)


def pack_embedding(vec: np.ndarray) -> bytes:
    v = np.asarray(vec, dtype=np.float32)
    if v.shape != (DIM,):
        raise ValueError(f"expected ({DIM},), got {v.shape}")
    return v.tobytes()


def unpack_embedding(blob: bytes) -> np.ndarray:
    out = np.frombuffer(blob, dtype=np.float32)
    if out.shape != (DIM,):
        raise ValueError(f"bad blob length {out.shape}")
    return out.copy()
