from dataclasses import dataclass

import cv2
import numpy as np

from framewise.contracts.enums import QualityFlag
from framewise.faces.align import align_face
from framewise.faces.model import get_model
from framewise.faces.quality import quality_flags


@dataclass
class FaceResult:
    bbox: np.ndarray          # (4,)
    det_score: float
    landmarks: np.ndarray     # (5,2)
    aligned: np.ndarray       # 112x112 BGR
    embedding: np.ndarray     # L2-normalized float32[512]
    flags: QualityFlag


def process_frame(img_bgr: np.ndarray) -> list[FaceResult]:
    """Detect -> align -> quality-gate -> embed every face in a frame."""
    model = get_model()
    out: list[FaceResult] = []
    for d in model.detect(img_bgr):
        aligned = align_face(img_bgr, d.landmarks)
        flags = quality_flags(d.det_score, d.bbox, aligned, d.landmarks)
        emb = model.embed(aligned)
        out.append(FaceResult(bbox=d.bbox, det_score=d.det_score,
                              landmarks=d.landmarks, aligned=aligned,
                              embedding=emb, flags=flags))
    return out
