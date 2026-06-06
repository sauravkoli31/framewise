from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from framewise.contracts.embeddings import l2_normalize

# CPU thread pinning for ONNX is configured via env vars at deploy time
# (OMP_NUM_THREADS / ORT settings in the Docker image); insightface constructs
# its ORT sessions internally and doesn't expose intra-op threads here.


@dataclass
class Detection:
    bbox: np.ndarray        # (4,) x1,y1,x2,y2
    landmarks: np.ndarray   # (5,2) eyes, nose, mouth corners
    det_score: float


class FaceModel:
    """Process-singleton wrapper over InsightFace buffalo_l (RetinaFace +
    ArcFace) on CPU ONNX Runtime."""

    def __init__(self) -> None:
        from insightface.app import FaceAnalysis
        self._app = FaceAnalysis(name="buffalo_l",
                                 providers=["CPUExecutionProvider"])
        # det_size 640 is the standard RetinaFace input; ctx_id=-1 => CPU
        self._app.prepare(ctx_id=-1, det_size=(640, 640))
        self._rec = self._app.models["recognition"]

    def detect(self, img_bgr: np.ndarray) -> list[Detection]:
        faces = self._app.get(img_bgr)
        out: list[Detection] = []
        for f in faces:
            out.append(Detection(
                bbox=np.asarray(f.bbox, dtype=np.float32),
                landmarks=np.asarray(f.kps, dtype=np.float32),
                det_score=float(f.det_score),
            ))
        return out

    def embed(self, aligned_bgr_112: np.ndarray) -> np.ndarray:
        """Embed an already-aligned 112x112 BGR crop -> L2-normalized float32[512].

        Uses ArcFaceONNX.get_feat(img) which returns (1, 512) float32.
        """
        feat = self._rec.get_feat(aligned_bgr_112)  # (1, 512)
        vec = np.asarray(feat, dtype=np.float32).reshape(-1)
        return l2_normalize(vec)


@lru_cache(maxsize=1)
def get_model() -> FaceModel:
    return FaceModel()
