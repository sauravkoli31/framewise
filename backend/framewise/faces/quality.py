import cv2
import numpy as np

from framewise.contracts.enums import QualityFlag

DET_MIN = 0.65
MIN_BBOX_PX = 50
BLUR_MIN = 60.0
YAW_MAX_DEG = 35.0


def _yaw_deg(landmarks: np.ndarray) -> float:
    """Rough yaw estimate from eye/nose horizontal asymmetry (0 = frontal)."""
    le, re, nose = landmarks[0], landmarks[1], landmarks[2]
    eye_mid_x = (le[0] + re[0]) / 2.0
    eye_dist = float(np.linalg.norm(re - le)) or 1.0
    return float(abs(nose[0] - eye_mid_x) / eye_dist) * 90.0


def quality_flags(det_score: float, bbox: np.ndarray,
                  aligned_crop: np.ndarray, landmarks: np.ndarray) -> QualityFlag:
    flags = QualityFlag.NONE
    if det_score < DET_MIN:
        flags |= QualityFlag.LOW_DET
    w = float(bbox[2] - bbox[0]); h = float(bbox[3] - bbox[1])
    if min(w, h) < MIN_BBOX_PX:
        flags |= QualityFlag.SMALL
    gray = cv2.cvtColor(aligned_crop, cv2.COLOR_BGR2GRAY)
    if cv2.Laplacian(gray, cv2.CV_64F).var() < BLUR_MIN:
        flags |= QualityFlag.BLURRY
    if _yaw_deg(landmarks) > YAW_MAX_DEG:
        flags |= QualityFlag.BAD_POSE
    return flags
