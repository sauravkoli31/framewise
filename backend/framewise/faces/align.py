import cv2
import numpy as np

# Canonical ArcFace 5-landmark destination template for a 112x112 crop
# (left eye, right eye, nose, left mouth, right mouth).
ARCFACE_DST = np.array([
    [38.2946, 51.6963],
    [73.5318, 51.5014],
    [56.0252, 71.7366],
    [41.5493, 92.3655],
    [70.7299, 92.2041],
], dtype=np.float32)


def align_face(img_bgr: np.ndarray, landmarks: np.ndarray) -> np.ndarray:
    """Similarity-transform `img_bgr` so the 5 `landmarks` map onto the canonical
    112x112 ArcFace template; return the 112x112 aligned BGR crop."""
    src = np.asarray(landmarks, dtype=np.float32).reshape(5, 2)
    M, _ = cv2.estimateAffinePartial2D(src, ARCFACE_DST, method=cv2.LMEDS)
    if M is None:
        M, _ = cv2.estimateAffinePartial2D(src, ARCFACE_DST)
    if M is None:
        # Degenerate landmarks (e.g. all coincident) — no similarity transform
        # exists, and warpAffine(M=None) raises, which would fail the whole
        # video's DETECT_FACES transaction over one detection. Fall back to a
        # plain resized window around the landmarks; the low-quality crop is
        # caught by the quality flags downstream.
        h, w = img_bgr.shape[:2]
        cx, cy = src.mean(axis=0)
        half = max(24.0, 1.5 * float(np.ptp(src, axis=0).max()))
        x1, y1 = max(0, int(cx - half)), max(0, int(cy - half))
        x2, y2 = min(w, int(cx + half)), min(h, int(cy + half))
        crop = img_bgr[y1:y2, x1:x2]
        if crop.size == 0:
            crop = img_bgr
        return cv2.resize(crop, (112, 112))
    return cv2.warpAffine(img_bgr, M, (112, 112), borderValue=0.0)
