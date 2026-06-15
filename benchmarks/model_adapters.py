"""Pluggable face-recognition adapters. Every adapter embeds an already-aligned
112x112 BGR crop into an L2-normalized float32 vector, so the detector/alignment
stage (detect.py) is held constant across models.

Device is abstract ("cpu"/"gpu") and resolves per backend:
  - InsightFace gpu -> production select_providers() ONNX EP preference
    (CUDA > TensorRT > ROCm > CoreML > CPU), filtered to what's installed.
  - AdaFace    gpu -> torch cuda, else mps, else DeviceUnavailable.
A gpu request with no real accelerator raises DeviceUnavailable (never silently
runs on CPU) so the matrix records an honest skip.
"""
import numpy as np

from framewise.contracts.embeddings import l2_normalize

INSIGHTFACE_PACKS = {"buffalo_l", "buffalo_s", "buffalo_m", "buffalo_sc", "antelopev2"}


class DeviceUnavailable(Exception):
    """Raised when a requested device has no real backend on this machine."""


def adaface_preprocess(aligned_bgr_112):
    """AdaFace inference preprocessing (matches upstream inference.py): the input
    is treated as BGR (our norm_crop output already is), scaled to [-1, 1], NCHW.
    Returns float32 (1, 3, 112, 112)."""
    x = (aligned_bgr_112.astype(np.float32) / 255.0 - 0.5) / 0.5
    return np.ascontiguousarray(x.transpose(2, 0, 1)[None], dtype=np.float32)


class InsightFaceRecognizer:
    def __init__(self, pack, device):
        import onnxruntime as ort

        from framewise.faces.model import select_providers

        self.name = pack
        if device == "gpu":
            providers = select_providers(set(ort.get_available_providers()))
            if providers[0] == "CPUExecutionProvider":
                raise DeviceUnavailable(f"{pack}: no ONNX accelerator available")
        else:
            providers = ["CPUExecutionProvider"]
        ctx_id = -1 if providers[0] == "CPUExecutionProvider" else 0
        # Load ONLY the recognition model. FaceAnalysis(allowed_modules=["recognition"])
        # can't be used: its __init__ asserts a detection model is present and crashes.
        # Detection/alignment is handled separately by detect.py.
        self._rec = self._recognition_model(pack, providers)
        self._rec.prepare(ctx_id=ctx_id)
        self.actual_backend = self._rec.session.get_providers()[0]
        try:                                   # output_shape last dim is the embed size
            self.dim = int(self._rec.output_shape[-1])
        except (TypeError, ValueError):        # dynamic/symbolic dim -> packs are all 512-d
            self.dim = 512

    @staticmethod
    def _recognition_model(pack, providers):
        """The recognition ONNX of an InsightFace pack, loaded directly via model_zoo
        (downloading the pack if it isn't cached). Globs recursively because some
        packs (e.g. antelopev2) extract into a nested <pack>/<pack>/ subdir while
        others (buffalo_l) are flat. Download goes through storage.ensure_available
        rather than FaceAnalysis, whose __init__ asserts a 'detection' module is
        present and crashes on packs where it isn't registered (antelopev2)."""
        import glob
        import os

        from insightface.model_zoo import get_model

        model_dir = os.path.expanduser(f"~/.insightface/models/{pack}")
        pattern = os.path.join(model_dir, "**", "*.onnx")
        if not glob.glob(pattern, recursive=True):
            from insightface.utils import storage
            storage.ensure_available("models", pack,
                                     root=os.path.expanduser("~/.insightface"))
        for f in sorted(glob.glob(pattern, recursive=True)):
            model = get_model(f, providers=providers)
            if getattr(model, "taskname", "") == "recognition":
                return model
        raise SystemExit(f"no recognition model found for pack {pack!r} in {model_dir}")

    def embed(self, aligned_bgr_112):
        feat = self._rec.get_feat(aligned_bgr_112)        # (1, dim)
        return l2_normalize(np.asarray(feat, dtype=np.float32).reshape(-1))


class AdaFaceRecognizer:
    def __init__(self, arch, ckpt, device):
        import torch

        from vendor.adaface import net

        self._torch = torch
        self.name = "adaface_" + arch.replace("_", "")   # ir_50 -> adaface_ir50
        if device == "gpu":
            if torch.cuda.is_available():
                dev = "cuda"
            elif torch.backends.mps.is_available():
                dev = "mps"
            else:
                raise DeviceUnavailable("adaface: no torch GPU (cuda/mps) available")
        else:
            dev = "cpu"
        self.device = self.actual_backend = dev
        model = net.build_model(arch)
        # weights_only=False: AdaFace ckpts are PyTorch-Lightning checkpoints (they
        # pickle a ModelCheckpoint callback), which torch>=2.6's weights_only=True
        # default rejects. Loading them therefore also needs pytorch-lightning
        # importable. (Safe here: the checkpoint is user-supplied.)
        state = torch.load(ckpt, map_location="cpu", weights_only=False)
        sd = state.get("state_dict", state) if isinstance(state, dict) else state
        stripped = {k[len("model."):]: v for k, v in sd.items() if k.startswith("model.")}
        model.load_state_dict(stripped or sd)   # Lightning ckpt -> stripped; raw state_dict -> sd
        self._model = model.eval().to(dev)
        self.dim = 512

    def embed(self, aligned_bgr_112):
        torch = self._torch
        x = torch.from_numpy(adaface_preprocess(aligned_bgr_112)).to(self.device)
        with torch.no_grad():
            feat, _ = self._model(x)
        return l2_normalize(feat[0].cpu().numpy().astype(np.float32))


def build_recognizer(model, device, adaface_ckpt):
    """Factory. `model` is a pack name, "arcface" (-> buffalo_l), or
    "adaface_ir50"/"adaface_ir101"."""
    if model == "arcface":
        print("note: 'arcface' aliases buffalo_l (its recognition net IS ArcFace)")
        model = "buffalo_l"
    if model.startswith("adaface_ir"):
        if not adaface_ckpt:
            raise SystemExit(f"{model} requires --adaface-ckpt PATH")
        arch = "ir_" + model[len("adaface_ir"):]          # adaface_ir50 -> ir_50
        return AdaFaceRecognizer(arch, adaface_ckpt, device)
    if model in INSIGHTFACE_PACKS:
        return InsightFaceRecognizer(model, device)
    raise SystemExit(f"unknown model {model!r}; choose from "
                     f"{sorted(INSIGHTFACE_PACKS)}, arcface, adaface_ir50, adaface_ir101")
