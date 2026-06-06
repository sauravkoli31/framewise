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
    return cv2.warpAffine(img_bgr, M, (112, 112), borderValue=0.0)
