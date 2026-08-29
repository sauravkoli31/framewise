import numpy as np


def bbox_vector(value, *, nullable: bool = False) -> list[float] | None:
    """Validate a durable `[x1, y1, x2, y2]` bounding box."""
    if value is None:
        if nullable:
            return None
        raise ValueError("bounding box is required")
    array = np.asarray(value, dtype=np.float32)
    if array.shape != (4,):
        raise ValueError(f"expected bounding box shape (4,), got {array.shape}")
    if not np.isfinite(array).all():
        raise ValueError("bounding box values must be finite")
    x1, y1, x2, y2 = array
    if x2 <= x1 or y2 <= y1:
        raise ValueError("bounding box must have positive width and height")
    return array.tolist()
