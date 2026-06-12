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


# Accelerator preference order. ORT silently drops providers it doesn't have
# (e.g. CoreML on Linux) and falls through to the next, so this list is safe to
# ship cross-platform. A future hardware-selection setting will override it.
PROVIDER_PREFERENCE = (
    "CUDAExecutionProvider",
    "CoreMLExecutionProvider",
    "CPUExecutionProvider",
)

# Human-readable labels for the UI / hardware panel.
PROVIDER_LABELS = {
    "CUDAExecutionProvider": "NVIDIA GPU (CUDA)",
    "TensorrtExecutionProvider": "NVIDIA GPU (TensorRT)",
    "ROCMExecutionProvider": "AMD GPU (ROCm)",
    "CoreMLExecutionProvider": "Apple GPU / Neural Engine (CoreML)",
    "CPUExecutionProvider": "CPU",
    "AzureExecutionProvider": "Azure",
}
_NON_ACCELERATORS = {"CPUExecutionProvider", "AzureExecutionProvider"}


def select_providers(available: set[str]) -> list[str]:
    """The provider list FaceModel uses, given the runtime's available providers:
    the highest-preference accelerators present, always with CPU as the tail."""
    return [p for p in PROVIDER_PREFERENCE if p in available] or ["CPUExecutionProvider"]


def provider_info() -> dict:
    """What hardware the face model runs on. Pure (does not construct the model),
    so the API process can report it without loading buffalo_l. The selection is
    deterministic from the installed runtime, so it matches what the worker uses."""
    import onnxruntime as ort

    available = list(ort.get_available_providers())
    selected = select_providers(set(available))
    active = selected[0]

    def label(p: str) -> str:
        return PROVIDER_LABELS.get(p, p)

    return {
        "active": active,
        "active_label": label(active),
        "using_gpu": active not in _NON_ACCELERATORS,
        "selected_providers": selected,
        "available": [
            {"provider": p, "label": label(p), "accelerator": p not in _NON_ACCELERATORS}
            for p in available
        ],
    }


class FaceModel:
    """Process-singleton wrapper over InsightFace buffalo_l (RetinaFace +
    ArcFace). Runs on the best available ONNX Runtime accelerator —
    CUDA > CoreML (Apple GPU/ANE) > CPU — auto-selected from what the installed
    runtime exposes. On Linux/Docker only CPU is present, so it runs on CPU; on
    macOS the CoreML EP (bundled in the macOS onnxruntime wheel) is used."""

    def __init__(self) -> None:
        import onnxruntime as ort
        from insightface.app import FaceAnalysis

        available = set(ort.get_available_providers())
        providers = select_providers(available)
        self.providers = providers
        # ctx_id MUST be >= 0 to keep a GPU provider: insightface's
        # prepare(ctx_id < 0) force-resets every session to CPUExecutionProvider,
        # which would override the provider list above. Use -1 only when CPU leads
        # (the no-accelerator case) so behaviour is unchanged there.
        ctx_id = -1 if providers[0] == "CPUExecutionProvider" else 0
        self._app = FaceAnalysis(name="buffalo_l", providers=providers)
        # det_size 640 is the standard RetinaFace input.
        self._app.prepare(ctx_id=ctx_id, det_size=(640, 640))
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
