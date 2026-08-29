from dataclasses import dataclass

import numpy as np

from framewise.contracts.enums import QualityFlag
from framewise.faces.align import align_face
from framewise.faces.model import get_model
from framewise.faces.quality import quality_flags


@dataclass
class DetectedFace:
    bbox: np.ndarray          # (4,)
    det_score: float
    landmarks: np.ndarray     # (5,2)
    aligned: np.ndarray       # 112x112 BGR
    flags: QualityFlag


@dataclass
class FaceResult:
    bbox: np.ndarray          # (4,)
    det_score: float
    landmarks: np.ndarray     # (5,2)
    aligned: np.ndarray       # 112x112 BGR
    embedding: np.ndarray     # L2-normalized float32[512]
    flags: QualityFlag


def detect_and_align(img_bgr: np.ndarray, model=None) -> list[DetectedFace]:
    """Detect -> align -> quality-gate every face in a frame (no embedding)."""
    model = model or get_model()
    out: list[DetectedFace] = []
    for d in model.detect(img_bgr):
        aligned = align_face(img_bgr, d.landmarks)
        flags = quality_flags(d.det_score, d.bbox, aligned, d.landmarks)
        out.append(DetectedFace(bbox=d.bbox, det_score=d.det_score,
                                landmarks=d.landmarks, aligned=aligned, flags=flags))
    return out


def process_frames(images: list[np.ndarray], model=None) -> list[list[FaceResult]]:
    """Detect+align every image, embed ALL aligned crops across the batch in one
    tensor-batched call, then regroup into one list[FaceResult] per input image
    (preserving per-frame order)."""
    model = model or get_model()
    per_image = [detect_and_align(img, model=model) for img in images]
    crops = [df.aligned for faces in per_image for df in faces]
    embs = model.embed_batch(crops)              # (total, 512); [] -> (0, 512)
    out: list[list[FaceResult]] = []
    k = 0
    for faces in per_image:
        frame: list[FaceResult] = []
        for df in faces:
            frame.append(FaceResult(bbox=df.bbox, det_score=df.det_score,
                                    landmarks=df.landmarks, aligned=df.aligned,
                                    embedding=embs[k], flags=df.flags))
            k += 1
        out.append(frame)
    return out


def process_frame(img_bgr: np.ndarray) -> list[FaceResult]:
    """Detect -> align -> quality-gate -> embed every face in a frame."""
    return process_frames([img_bgr])[0]
