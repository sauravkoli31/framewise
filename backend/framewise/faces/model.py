import os
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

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


def _load_recognition_dynbatch(providers: list[str], ctx_id: int, model_root):
    """buffalo_l's ArcFace recognition model, loaded with a dynamic output batch
    dim so get_feat can embed a batch of crops in one call. Stock buffalo_l
    declares a fixed {1,512} output; CPU/CoreML tolerate a batched {N,512} output
    with a warning, but the CUDA EP hard-crashes on it — patching the output dim
    to dynamic fixes all three. The pack is already on disk (the detection app
    downloads it first)."""
    import glob
    import os

    import onnx
    import onnxruntime as ort
    from insightface.model_zoo import get_model as _zoo_get_model
    from insightface.model_zoo.arcface_onnx import ArcFaceONNX

    model_dir = os.path.join(os.fspath(model_root), "models", "buffalo_l")
    rec_file = next(
        (f for f in sorted(glob.glob(os.path.join(model_dir, "**", "*.onnx"),
                                     recursive=True))
         if getattr(_zoo_get_model(f, providers=["CPUExecutionProvider"]),
                    "taskname", "") == "recognition"),
        None,
    )
    if rec_file is None:
        raise RuntimeError(f"buffalo_l recognition model not found in {model_dir}")
    m = onnx.load(rec_file)
    for tensor in list(m.graph.input) + list(m.graph.output):
        dim0 = tensor.type.tensor_type.shape.dim[0]
        dim0.ClearField("dim_value")
        dim0.dim_param = "N"
    session = ort.InferenceSession(m.SerializeToString(), providers=providers)
    rec = ArcFaceONNX(rec_file, session)
    rec.prepare(ctx_id=ctx_id)
    return rec


class FaceModel:
    """Process-singleton wrapper over InsightFace buffalo_l (RetinaFace +
    ArcFace). Runs on the best available ONNX Runtime accelerator —
    CUDA > CoreML (Apple GPU/ANE) > CPU — auto-selected from what the installed
    runtime exposes. On Linux/Docker only CPU is present, so it runs on CPU; on
    macOS the CoreML EP (bundled in the macOS onnxruntime wheel) is used.

    Detection uses a detection-only FaceAnalysis app (no per-face recognition
    during .get()). Recognition is loaded separately via
    _load_recognition_dynbatch so embed_batch can embed N crops in one call."""

    def __init__(self, model_root=None) -> None:
        import onnxruntime as ort
        from insightface.app import FaceAnalysis

        if model_root is None:
            from framewise.config import get_settings

            model_root = get_settings().model_root
        model_root = os.fspath(model_root)

        available = set(ort.get_available_providers())
        providers = select_providers(available)
        self.providers = providers
        # ctx_id MUST be >= 0 to keep a GPU provider (insightface prepare(ctx_id<0)
        # force-resets every session to CPU). Use -1 only when CPU leads.
        ctx_id = -1 if providers[0] == "CPUExecutionProvider" else 0
        # Detection-only: a full FaceAnalysis app would also run ArcFace recognition
        # per face inside .get() (batch=1), defeating the batched embed below.
        self._app = FaceAnalysis(name="buffalo_l", root=model_root,
                                 allowed_modules=["detection"],
                                 providers=providers)
        self._app.prepare(ctx_id=ctx_id, det_size=(640, 640))
        self._rec = _load_recognition_dynbatch(providers, ctx_id, model_root)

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

    def embed_batch(self, crops: list[np.ndarray]) -> np.ndarray:
        """Embed a list of aligned 112x112 BGR crops -> (N, 512) L2-normalized
        float32, in one tensor-batched get_feat call. Empty list -> (0, 512)."""
        if not crops:
            return np.zeros((0, 512), dtype=np.float32)
        feats = np.asarray(self._rec.get_feat(crops), dtype=np.float32)
        feats = feats.reshape(len(crops), -1)
        norms = np.linalg.norm(feats, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return (feats / norms).astype(np.float32)

    def embed(self, aligned_bgr_112: np.ndarray) -> np.ndarray:
        """Embed one aligned 112x112 BGR crop -> L2-normalized float32[512]."""
        return self.embed_batch([aligned_bgr_112])[0]


@lru_cache(maxsize=2)
def get_model(model_root=None) -> FaceModel:
    return FaceModel(model_root=model_root)
