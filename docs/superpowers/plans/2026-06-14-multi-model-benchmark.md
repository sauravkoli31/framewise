# Multi-model × CPU/GPU Benchmark Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the `benchmarks/` harness to compare multiple face-recognition models (InsightFace packs + AdaFace) across CPU and the local GPU, measuring both speed and accuracy.

**Architecture:** A fixed detector (buffalo_l RetinaFace) aligns every face to a 112×112 crop; pluggable `Recognizer` adapters embed the identical crops, isolating the recognition model. Speed (latency/throughput/CPU↔GPU parity) and accuracy (LFW verification + optional labeled-folder verification & clustering) are reported per model × device. Device selection is runtime-detected per platform (reusing production's `select_providers`), never hardcoded.

**Tech Stack:** Python, NumPy, OpenCV, InsightFace + ONNX Runtime, PyTorch (optional, AdaFace only), scikit-learn, matplotlib.

---

## File Structure

New files under `benchmarks/`:
- `verification.py` — verification metrics (ROC-AUC, acc@best-threshold w/ optional k-fold, TAR@FAR). Pure NumPy/sklearn.
- `lfw.py` — LFW `pairs.txt` parsing, image-path resolution, and download/extract helper.
- `model_adapters.py` — `Recognizer` protocol, `InsightFaceRecognizer`, `AdaFaceRecognizer`, `adaface_preprocess`, `build_recognizer`, `DeviceUnavailable`.
- `detect.py` — shared `Detector` (detection-only buffalo_l), `best_face`, `crops_from_video`.
- `accuracy.py` — LFW cosine collection + labeled-folder loading & metrics (reuses `verification`, `metrics`, `framewise.faces.core`).
- `run_models.py` — CLI orchestrator wiring detector + adapters + speed + accuracy → `results/models.json`.
- `vendor/__init__.py`, `vendor/adaface/__init__.py`, `vendor/adaface/net.py` — vendored AdaFace backbone (fetched, MIT).
- `tests/test_verification.py`, `tests/test_lfw.py`, `tests/test_model_adapters.py`, `tests/test_detect.py`, `tests/test_accuracy.py` — CI-safe unit tests (no model/data downloads).

Modified:
- `benchmarks/requirements.txt` — add optional torch note.
- `benchmarks/README.md` — document `run_models.py`, per-platform install, data policy.
- `benchmarks/make_charts.py` — add model-comparison charts.
- `.gitignore` — explicit `benchmarks/data/` + `*.ckpt`.
- `Makefile` — add `bench-models` target.

**Conventions:** tests run via `cd benchmarks && . ../backend/.venv/bin/activate && pytest -q`. The benchmarks-root `conftest.py` puts `benchmarks/` on `sys.path`, so modules import by bare name (`import verification`). Scripts run from `benchmarks/`, so `from vendor.adaface import net` resolves. Commit messages are plain (no co-author footers).

---

## Task 1: Scaffolding — requirements, gitignore, vendor package

**Files:**
- Modify: `benchmarks/requirements.txt`
- Modify: `.gitignore`
- Create: `benchmarks/vendor/__init__.py`, `benchmarks/vendor/adaface/__init__.py`

- [ ] **Step 1: Add optional torch to requirements**

Append to `benchmarks/requirements.txt`:

```
# AdaFace only (optional). Install the platform-appropriate wheel yourself:
#   CUDA box:      pip install torch --index-url https://download.pytorch.org/whl/cu121
#   Apple Silicon: pip install torch            (default wheel includes MPS)
#   CPU-only:      pip install torch --index-url https://download.pytorch.org/whl/cpu
# InsightFace-only runs do NOT need torch.
```

- [ ] **Step 2: Add gitignore entries**

Append to `.gitignore`:

```
# Benchmark datasets and model checkpoints (never commit real face data / weights)
benchmarks/data/
*.ckpt
```

- [ ] **Step 3: Create empty vendor package markers**

Create `benchmarks/vendor/__init__.py` with content:

```python
```

Create `benchmarks/vendor/adaface/__init__.py` with content:

```python
```

- [ ] **Step 4: Verify gitignore covers data dir**

Run: `git check-ignore benchmarks/data/lfw/pairs.txt benchmarks/foo.ckpt`
Expected: both paths printed (meaning ignored).

- [ ] **Step 5: Commit**

```bash
git add benchmarks/requirements.txt .gitignore benchmarks/vendor/
git commit -m "chore(bench): scaffold multi-model benchmark (deps, gitignore, vendor pkg)"
```

---

## Task 2: Verification metrics (`verification.py`)

**Files:**
- Create: `benchmarks/verification.py`
- Test: `benchmarks/tests/test_verification.py`

- [ ] **Step 1: Write the failing test**

Create `benchmarks/tests/test_verification.py`:

```python
import numpy as np
import pytest

from verification import best_threshold_accuracy, verification_metrics


def test_best_threshold_perfectly_separable():
    cos = np.array([0.9, 0.9, 0.1, 0.1])
    labels = np.array([1, 1, 0, 0])
    acc, thr = best_threshold_accuracy(cos, labels)
    assert acc == 1.0
    assert 0.1 < thr <= 0.9


def test_metrics_no_folds_separable():
    cos = np.array([0.9, 0.8, 0.1, 0.2])
    labels = np.array([1, 1, 0, 0])
    m = verification_metrics(cos, labels)
    assert m["auc"] == 1.0
    assert m["accuracy"] == 1.0
    assert m["accuracy_std"] == 0.0
    assert m["tar_at_far_1e-3"] == pytest.approx(1.0)
    assert m["n_pairs"] == 4


def test_metrics_kfold_separable():
    cos = np.array([0.9, 0.9, 0.1, 0.1, 0.85, 0.95, 0.15, 0.05])
    labels = np.array([1, 1, 0, 0, 1, 1, 0, 0])
    folds = np.array([0, 0, 0, 0, 1, 1, 1, 1])
    m = verification_metrics(cos, labels, folds=folds)
    assert m["accuracy"] == 1.0
    assert m["accuracy_std"] == 0.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_verification.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'verification'`.

- [ ] **Step 3: Write the implementation**

Create `benchmarks/verification.py`:

```python
"""Face-verification metrics: ROC-AUC, accuracy at best threshold (optionally
the LFW 10-fold protocol), and TAR@FAR. Operates on cosine similarities of
L2-normalized embedding pairs and same(1)/different(0) labels."""
import numpy as np
from sklearn.metrics import roc_auc_score, roc_curve


def best_threshold_accuracy(cosines, labels):
    """Threshold (from the observed cosines) that maximizes accuracy, and that
    accuracy. Ties resolved toward the first-seen threshold."""
    cosines = np.asarray(cosines, dtype=np.float64)
    labels = np.asarray(labels)
    if len(cosines) == 0:
        return 0.0, 0.0
    best_acc, best_t = -1.0, float(cosines.min())
    for t in np.unique(cosines):
        acc = float(((cosines >= t).astype(int) == labels).mean())
        if acc > best_acc:
            best_acc, best_t = acc, float(t)
    return best_acc, best_t


def _kfold_accuracy(cosines, labels, folds):
    """LFW protocol: for each fold, choose the threshold on the other folds,
    score the held-out fold. Returns (mean_acc, std_acc, mean_threshold)."""
    accs, thrs = [], []
    for f in np.unique(folds):
        test = folds == f
        train = ~test
        if not train.any():            # degenerate single-fold input
            train = test
        _, t = best_threshold_accuracy(cosines[train], labels[train])
        accs.append(float(((cosines[test] >= t).astype(int) == labels[test]).mean()))
        thrs.append(t)
    return float(np.mean(accs)), float(np.std(accs)), float(np.mean(thrs))


def _tar_at_far(cosines, labels, far_target):
    fpr, tpr, _ = roc_curve(labels, cosines)
    return float(np.interp(far_target, fpr, tpr))


def verification_metrics(cosines, labels, folds=None, far_target=1e-3):
    """ROC-AUC, accuracy (k-fold if `folds` given, else single best threshold),
    TAR@FAR, and best threshold. Vacuously safe on empty / single-class input."""
    cosines = np.asarray(cosines, dtype=np.float64)
    labels = np.asarray(labels).astype(int)
    n = int(len(cosines))
    if n == 0 or len(np.unique(labels)) < 2:
        return {"auc": float("nan"), "accuracy": 0.0, "accuracy_std": 0.0,
                "tar_at_far_1e-3": 0.0, "threshold": 0.0, "n_pairs": n}
    if folds is not None:
        acc, acc_std, thr = _kfold_accuracy(cosines, labels, np.asarray(folds))
    else:
        acc, thr = best_threshold_accuracy(cosines, labels)
        acc_std = 0.0
    return {"auc": float(roc_auc_score(labels, cosines)),
            "accuracy": acc, "accuracy_std": acc_std,
            "tar_at_far_1e-3": _tar_at_far(cosines, labels, far_target),
            "threshold": thr, "n_pairs": n}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_verification.py -q`
Expected: PASS (3 passed).

- [ ] **Step 5: Commit**

```bash
git add benchmarks/verification.py benchmarks/tests/test_verification.py
git commit -m "feat(bench): verification metrics (AUC, k-fold accuracy, TAR@FAR)"
```

---

## Task 3: LFW pairs loader (`lfw.py`)

**Files:**
- Create: `benchmarks/lfw.py`
- Test: `benchmarks/tests/test_lfw.py`

- [ ] **Step 1: Write the failing test**

Create `benchmarks/tests/test_lfw.py`:

```python
from pathlib import Path

from lfw import parse_pairs, image_path


def test_parse_pairs_one_fold():
    text = "1\t1\nAlice\t1\t2\nAlice\t1\tBob\t3\n"
    pairs, folds = parse_pairs(text)
    assert pairs == [("Alice", 1, "Alice", 2, 1),
                     ("Alice", 1, "Bob", 3, 0)]
    assert folds == [0, 0]


def test_parse_pairs_two_folds_counts():
    rows = ["2\t1"]
    for fold in range(2):
        rows.append(f"P{fold}\t1\t2")           # matched
        rows.append(f"A{fold}\t1\tB{fold}\t2")  # mismatched
    pairs, folds = parse_pairs("\n".join(rows))
    assert len(pairs) == 4
    assert folds == [0, 0, 1, 1]
    assert [p[4] for p in pairs] == [1, 0, 1, 0]


def test_image_path_zero_pads():
    p = image_path("/data/lfw", "Abel_Pacheco", 4)
    assert p == Path("/data/lfw/lfw-deepfunneled/Abel_Pacheco/Abel_Pacheco_0004.jpg")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_lfw.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'lfw'`.

- [ ] **Step 3: Write the implementation**

Create `benchmarks/lfw.py`:

```python
"""LFW (Labeled Faces in the Wild) verification protocol loader.

LFW images are real-person photos for RESEARCH benchmarking only. They are
downloaded locally and NEVER committed (gitignored under benchmarks/data/),
consistent with the fixtures/ license policy.

pairs.txt format (official): first line "<n_folds>\\t<n_per>"; then per fold
n_per MATCHED lines "name<TAB>i<TAB>j" followed by n_per MISMATCHED lines
"name1<TAB>i<TAB>name2<TAB>j". Image files live at
lfw-deepfunneled/<name>/<name>_<idx:04d>.jpg.
"""
import tarfile
import urllib.request
from pathlib import Path

IMAGES_URL = "http://vis-www.cs.umass.edu/lfw/lfw-deepfunneled.tgz"
PAIRS_URL = "http://vis-www.cs.umass.edu/lfw/pairs.txt"


def parse_pairs(text):
    """Returns (pairs, folds): pairs is a list of
    (nameA, idxA, nameB, idxB, label) with label 1=same / 0=different;
    folds[i] is the 0-based fold index of pairs[i]."""
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    n_folds, n_per = (int(x) for x in lines[0].split())
    pairs, folds, i = [], [], 1
    for fold in range(n_folds):
        for _ in range(n_per):                       # matched
            name, a, b = lines[i].split("\t"); i += 1
            pairs.append((name, int(a), name, int(b), 1)); folds.append(fold)
        for _ in range(n_per):                       # mismatched
            n1, a, n2, b = lines[i].split("\t"); i += 1
            pairs.append((n1, int(a), n2, int(b), 0)); folds.append(fold)
    return pairs, folds


def image_path(base, name, idx):
    return Path(base) / "lfw-deepfunneled" / name / f"{name}_{int(idx):04d}.jpg"


def ensure_lfw(base):
    """Download + extract LFW into `base` if absent. Returns the base Path."""
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    pairs = base / "pairs.txt"
    if not pairs.exists():
        print(f"downloading {PAIRS_URL} ...")
        urllib.request.urlretrieve(PAIRS_URL, pairs)
    if not (base / "lfw-deepfunneled").exists():
        tgz = base / "lfw-deepfunneled.tgz"
        if not tgz.exists():
            print(f"downloading {IMAGES_URL} (~170MB) ...")
            urllib.request.urlretrieve(IMAGES_URL, tgz)
        print("extracting images ...")
        with tarfile.open(tgz) as tf:
            tf.extractall(base)
    return base


def load_pairs(base):
    """ensure_lfw + parse_pairs convenience. Returns (base, pairs, folds)."""
    base = ensure_lfw(base)
    pairs, folds = parse_pairs((base / "pairs.txt").read_text())
    return base, pairs, folds
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_lfw.py -q`
Expected: PASS (3 passed).

- [ ] **Step 5: Commit**

```bash
git add benchmarks/lfw.py benchmarks/tests/test_lfw.py
git commit -m "feat(bench): LFW pairs parser + download helper"
```

---

## Task 4: Vendor the AdaFace backbone (`vendor/adaface/net.py`)

**Files:**
- Create: `benchmarks/vendor/adaface/net.py` (fetched)
- Create: `benchmarks/vendor/adaface/SOURCE.md`

- [ ] **Step 1: Fetch the upstream backbone definition**

Run from repo root:

```bash
curl -fsSL https://raw.githubusercontent.com/mk-minchul/AdaFace/master/net.py \
  -o benchmarks/vendor/adaface/net.py
```

Expected: file written (~10–15 KB), no error.

- [ ] **Step 2: Verify it exposes `build_model`**

Run: `grep -n "def build_model" benchmarks/vendor/adaface/net.py`
Expected: one match (e.g. `def build_model(model_name='ir_50'):`).

If the function is absent or the file failed to download, stop and report — do not hand-write the backbone.

- [ ] **Step 3: Record provenance**

Create `benchmarks/vendor/adaface/SOURCE.md`:

```markdown
# Vendored: AdaFace backbone

- Source: https://github.com/mk-minchul/AdaFace (`net.py`)
- License: MIT
- Used by: `benchmarks/model_adapters.py` (AdaFaceRecognizer)

Only the network definition is vendored. Pretrained checkpoints are NOT
committed — download them yourself and pass via `--adaface-ckpt`
(see benchmarks/README.md).
```

- [ ] **Step 4: Smoke-import the backbone (requires torch; skip if absent)**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && python -c "import torch; from vendor.adaface import net; net.build_model('ir_50'); print('ok')" || echo "torch not installed — skipping (expected if AdaFace unused)"`
Expected: `ok` if torch installed, else the skip message.

- [ ] **Step 5: Commit**

```bash
git add benchmarks/vendor/adaface/net.py benchmarks/vendor/adaface/SOURCE.md
git commit -m "vendor(bench): AdaFace backbone net.py (MIT)"
```

---

## Task 5: Model adapters (`model_adapters.py`)

**Files:**
- Create: `benchmarks/model_adapters.py`
- Test: `benchmarks/tests/test_model_adapters.py`

- [ ] **Step 1: Write the failing test**

Create `benchmarks/tests/test_model_adapters.py`:

```python
import numpy as np
import pytest

from model_adapters import adaface_preprocess, build_recognizer, DeviceUnavailable


def test_adaface_preprocess_shape_and_range():
    crop = np.full((112, 112, 3), 255, dtype=np.uint8)
    x = adaface_preprocess(crop)
    assert x.shape == (1, 3, 112, 112)
    assert x.dtype == np.float32
    # (255/255 - 0.5)/0.5 == 1.0 ; a zero pixel -> -1.0
    assert x.max() == pytest.approx(1.0)
    crop0 = np.zeros((112, 112, 3), dtype=np.uint8)
    assert adaface_preprocess(crop0).min() == pytest.approx(-1.0)


def test_build_recognizer_unknown_model():
    with pytest.raises(SystemExit):
        build_recognizer("not_a_model", "cpu", None)


def test_build_recognizer_adaface_requires_ckpt():
    with pytest.raises(SystemExit):
        build_recognizer("adaface_ir50", "cpu", None)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_model_adapters.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'model_adapters'`.

- [ ] **Step 3: Write the implementation**

Create `benchmarks/model_adapters.py`:

```python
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
        from insightface.app import FaceAnalysis

        from framewise.faces.model import select_providers

        self.name = pack
        if device == "gpu":
            providers = select_providers(set(ort.get_available_providers()))
            if providers[0] == "CPUExecutionProvider":
                raise DeviceUnavailable(f"{pack}: no ONNX accelerator available")
        else:
            providers = ["CPUExecutionProvider"]
        ctx_id = -1 if providers[0] == "CPUExecutionProvider" else 0
        app = FaceAnalysis(name=pack, allowed_modules=["recognition"],
                           providers=providers)
        app.prepare(ctx_id=ctx_id)
        self._rec = app.models["recognition"]
        self.actual_backend = self._rec.session.get_providers()[0]
        try:                                   # output_shape last dim is the embed size
            self.dim = int(self._rec.output_shape[-1])
        except (TypeError, ValueError):        # dynamic/symbolic dim -> packs are all 512-d
            self.dim = 512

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
        state = torch.load(ckpt, map_location="cpu")
        sd = state.get("state_dict", state)
        sd = {k[len("model."):]: v for k, v in sd.items() if k.startswith("model.")}
        model.load_state_dict(sd)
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_model_adapters.py -q`
Expected: PASS (3 passed). (The pure-NumPy + factory tests don't import torch or load models.)

- [ ] **Step 5: Commit**

```bash
git add benchmarks/model_adapters.py benchmarks/tests/test_model_adapters.py
git commit -m "feat(bench): pluggable recognition adapters (InsightFace + AdaFace)"
```

---

## Task 6: Shared detector + crop sourcing (`detect.py`)

**Files:**
- Create: `benchmarks/detect.py`
- Test: `benchmarks/tests/test_detect.py`

- [ ] **Step 1: Write the failing test (pure helper only — no model load)**

Create `benchmarks/tests/test_detect.py`:

```python
import numpy as np

from detect import best_face


def test_best_face_picks_highest_score():
    a = (np.zeros((112, 112, 3), np.uint8), 0.4, np.zeros(4))
    b = (np.ones((112, 112, 3), np.uint8), 0.9, np.zeros(4))
    chosen = best_face([a, b])
    assert chosen is b


def test_best_face_empty_is_none():
    assert best_face([]) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_detect.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'detect'`.

- [ ] **Step 3: Write the implementation**

Create `benchmarks/detect.py`:

```python
"""Shared detection + alignment held constant across recognition models.

One buffalo_l RetinaFace detector aligns each face to a 112x112 BGR crop via
insightface's norm_crop (the ArcFace 5-point similarity transform). Recognition
models then embed identical crops, so comparisons isolate recognition."""
import time
from pathlib import Path

import numpy as np


def best_face(aligned):
    """Highest-det_score entry of a list of (crop, score, bbox), or None."""
    return max(aligned, key=lambda t: t[1], default=None)


class Detector:
    def __init__(self, device="gpu", det_size=(640, 640)):
        import onnxruntime as ort
        from insightface.app import FaceAnalysis

        from framewise.faces.model import select_providers

        if device == "gpu":
            providers = select_providers(set(ort.get_available_providers()))
        else:
            providers = ["CPUExecutionProvider"]
        ctx_id = -1 if providers[0] == "CPUExecutionProvider" else 0
        self.app = FaceAnalysis(name="buffalo_l", allowed_modules=["detection"],
                                providers=providers)
        self.app.prepare(ctx_id=ctx_id, det_size=det_size)
        self.actual_backend = self.app.models["detection"].session.get_providers()[0]

    def aligned_faces(self, img_bgr):
        """All detected faces as (crop112_bgr, det_score, bbox)."""
        from insightface.utils import face_align

        out = []
        for f in self.app.get(img_bgr):
            crop = face_align.norm_crop(img_bgr, f.kps, image_size=112)
            out.append((crop, float(f.det_score), np.asarray(f.bbox, np.float32)))
        return out

    def best_crop(self, img_bgr):
        """Aligned crop of the highest-scoring face in an image, or None."""
        chosen = best_face(self.aligned_faces(img_bgr))
        return chosen[0] if chosen else None


def crops_from_video(detector, video, max_frames, max_faces):
    """Decode the video (reusing run_pipeline.decode_frames) and return up to
    `max_faces` aligned crops, plus mean per-frame detect ms and face count."""
    from run_pipeline import decode_frames

    frames, _ = decode_frames(Path(video), max_frames)
    crops, per_frame_ms = [], []
    for fr in frames:
        t = time.perf_counter()
        faces = detector.aligned_faces(fr)
        per_frame_ms.append(1000 * (time.perf_counter() - t))
        crops.extend(c for c, _, _ in faces)
        if len(crops) >= max_faces:
            break
    return crops[:max_faces], float(np.mean(per_frame_ms)) if per_frame_ms else 0.0
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_detect.py -q`
Expected: PASS (2 passed).

- [ ] **Step 5: Commit**

```bash
git add benchmarks/detect.py benchmarks/tests/test_detect.py
git commit -m "feat(bench): shared buffalo_l detector + alignment + crop sourcing"
```

---

## Task 7: Accuracy collection (`accuracy.py`)

**Files:**
- Create: `benchmarks/accuracy.py`
- Test: `benchmarks/tests/test_accuracy.py`

- [ ] **Step 1: Write the failing test (pure aggregation via a fake recognizer)**

Create `benchmarks/tests/test_accuracy.py`:

```python
import numpy as np

from accuracy import all_pairs_cosines, labeled_metrics


class FakeRec:
    """Returns a fixed unit vector per label encoded in crop[0,0,0]."""
    dim = 4

    def embed(self, crop):
        label = int(crop[0, 0, 0])
        v = np.zeros(4, np.float32)
        v[label] = 1.0
        return v


def _crop(label):
    c = np.zeros((112, 112, 3), np.uint8)
    c[0, 0, 0] = label
    return c


def test_all_pairs_cosines_labels():
    embs = np.array([[1, 0], [1, 0], [0, 1]], np.float32)
    labels = np.array([0, 0, 1])
    cos, pl = all_pairs_cosines(embs, labels)
    # pairs: (0,1)->same cos1, (0,2)->diff cos0, (1,2)->diff cos0
    assert list(pl) == [1, 0, 0]
    assert cos[0] == 1.0 and cos[1] == 0.0


def test_labeled_metrics_perfect_separation():
    crops = [_crop(0), _crop(0), _crop(1), _crop(1)]
    labels = [0, 0, 1, 1]
    out = labeled_metrics(FakeRec(), crops, labels, cluster_cos=0.45)
    assert out["verification"]["accuracy"] == 1.0
    assert out["clustering"]["precision"] == 1.0
    assert out["clustering"]["recall"] == 1.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_accuracy.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'accuracy'`.

- [ ] **Step 3: Write the implementation**

Create `benchmarks/accuracy.py`:

```python
"""Accuracy collection for the model benchmark: LFW verification (pairs) and
labeled-folder verification + clustering. Detection/alignment is done once per
unique image (model-independent) and cached; each model embeds the crops."""
from pathlib import Path

import cv2
import numpy as np

from framewise.faces.cluster_config import CLUSTER_COS
from framewise.faces.core import greedy_threshold_labels

from metrics import evaluate
from verification import verification_metrics

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp"}


def all_pairs_cosines(embs, labels):
    """Cosines and same/different labels for every i<j pair. embs are
    L2-normalized so cosine == dot. Returns (cosines, pair_labels) arrays."""
    embs = np.asarray(embs, np.float32)
    labels = np.asarray(labels)
    cos, pl = [], []
    for i in range(len(embs)):
        for j in range(i + 1, len(embs)):
            cos.append(float(np.dot(embs[i], embs[j])))
            pl.append(1 if labels[i] == labels[j] else 0)
    return np.asarray(cos), np.asarray(pl, int)


def _crop_cache_get(cache, detector, path):
    path = Path(path)
    if path in cache:
        return cache[path]
    img = cv2.imread(str(path))
    crop = detector.best_crop(img) if img is not None else None
    cache[path] = crop
    return crop


def lfw_metrics(detector, rec, base, pairs, folds, crop_cache):
    """Embed both images of each LFW pair with `rec`; verification metrics over
    the 10-fold protocol. Pairs with an undetectable face are skipped+counted."""
    from lfw import image_path

    cos, labels, fld, skipped = [], [], [], 0
    for (nA, iA, nB, iB, label), fold in zip(pairs, folds):
        cA = _crop_cache_get(crop_cache, detector, image_path(base, nA, iA))
        cB = _crop_cache_get(crop_cache, detector, image_path(base, nB, iB))
        if cA is None or cB is None:
            skipped += 1
            continue
        eA, eB = rec.embed(cA), rec.embed(cB)
        cos.append(float(np.dot(eA, eB))); labels.append(label); fld.append(fold)
    m = verification_metrics(np.asarray(cos), np.asarray(labels), folds=np.asarray(fld))
    m["skipped_pairs"] = skipped
    return m


def load_labeled(detector, root):
    """Walk root/<person>/<img>; return (crops, int_labels, label_names).
    Highest-scoring face per image; images with no face are skipped."""
    root = Path(root)
    crops, labels, names = [], [], []
    for person_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        label = len(names)
        names.append(person_dir.name)
        for img_path in sorted(person_dir.iterdir()):
            if img_path.suffix.lower() not in IMG_EXTS:
                continue
            img = cv2.imread(str(img_path))
            crop = detector.best_crop(img) if img is not None else None
            if crop is not None:
                crops.append(crop); labels.append(label)
    return crops, labels, names


def labeled_metrics(rec, crops, labels, cluster_cos=CLUSTER_COS):
    """Verification (all-pairs) + clustering quality (greedy_threshold_labels vs
    labels) for one recognizer on a labeled crop set."""
    embs = np.stack([rec.embed(c) for c in crops]) if crops else np.zeros((0, 1))
    cos, pl = all_pairs_cosines(embs, labels)
    ver = verification_metrics(cos, pl)
    pred = greedy_threshold_labels(embs, cluster_cos, 2) if len(embs) else []
    clu = evaluate(np.asarray(labels), np.asarray(pred))
    clu["cluster_cos"] = cluster_cos
    return {"verification": ver, "clustering": clu, "n_faces": int(len(embs))}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_accuracy.py -q`
Expected: PASS (2 passed).

- [ ] **Step 5: Commit**

```bash
git add benchmarks/accuracy.py benchmarks/tests/test_accuracy.py
git commit -m "feat(bench): LFW + labeled-folder accuracy collection"
```

---

## Task 8: Orchestrator + CLI (`run_models.py`)

**Files:**
- Create: `benchmarks/run_models.py`
- Test: `benchmarks/tests/test_run_models.py`

- [ ] **Step 1: Write the failing test (pure helpers: parity + speed via fake rec)**

Create `benchmarks/tests/test_run_models.py`:

```python
import numpy as np

from run_models import measure_speed, parity


class FakeRec:
    actual_backend = "FakeEP"

    def embed(self, crop):
        return np.ones(4, np.float32) / 2.0   # already unit-norm


def test_measure_speed_shapes():
    crops = [np.zeros((112, 112, 3), np.uint8) for _ in range(5)]
    stats, embs = measure_speed(FakeRec(), crops)
    assert stats["embeds_per_s"] > 0
    assert stats["actual_backend"] == "FakeEP"
    assert embs.shape == (5, 4)


def test_parity_identical_is_one():
    a = np.tile(np.array([1.0, 0, 0, 0], np.float32), (3, 1))
    out = parity(a, a.copy())
    assert out["cosine_mean"] == 1.0
    assert out["cosine_min"] == 1.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_run_models.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'run_models'`.

- [ ] **Step 3: Write the implementation**

Create `benchmarks/run_models.py`:

```python
"""Multi-model x CPU/GPU benchmark: speed + accuracy.

Holds detection/alignment constant (buffalo_l RetinaFace) and embeds identical
crops with each recognition model, so comparisons isolate recognition. Device is
runtime-detected per platform; an unavailable GPU is skipped + logged.

Usage (from benchmarks/):
    python run_models.py --models buffalo_l,buffalo_s,antelopev2,adaface_ir50 \\
        --devices cpu,gpu [--video V.mov] [--lfw] [--labeled-dir DIR] \\
        [--adaface-ckpt CKPT] [--max-faces 500] [--out results/models.json]
At least one data source (--video / --lfw / --labeled-dir) is required.
"""
import argparse
import json
import platform
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort

from accuracy import labeled_metrics, lfw_metrics, load_labeled
from detect import Detector, crops_from_video
from model_adapters import DeviceUnavailable, build_recognizer


def measure_speed(rec, crops):
    """One pass over crops. Returns (stats, embeddings (N, dim))."""
    t0 = time.perf_counter()
    rec.embed(crops[0])                       # warmup (accelerator compile)
    warmup_s = time.perf_counter() - t0
    per, embs = [], []
    for c in crops:
        t = time.perf_counter()
        e = rec.embed(c)
        per.append(time.perf_counter() - t)
        embs.append(e)
    per = np.asarray(per)
    stats = {
        "warmup_s": round(warmup_s, 3),
        "per_embed_ms_mean": round(1000 * float(per.mean()), 3),
        "per_embed_ms_p95": round(1000 * float(np.percentile(per, 95)), 3),
        "embeds_per_s": round(len(crops) / float(per.sum()), 1),
        "actual_backend": rec.actual_backend,
    }
    return stats, np.asarray(embs, np.float32)


def parity(embs_a, embs_b):
    """Per-crop cosine between two device runs of the same model (unit vectors)."""
    n = min(len(embs_a), len(embs_b))
    if n == 0:
        return {"cosine_mean": None, "cosine_min": None}
    cos = np.sum(embs_a[:n] * embs_b[:n], axis=1)
    return {"cosine_mean": round(float(cos.mean()), 6),
            "cosine_min": round(float(cos.min()), 6)}


def _gpu_name():
    try:
        import torch
        if torch.cuda.is_available():
            return torch.cuda.get_device_name(0)
        if torch.backends.mps.is_available():
            return "Apple GPU (MPS)"
    except Exception:
        pass
    avail = set(ort.get_available_providers())
    if "CUDAExecutionProvider" in avail:
        return "NVIDIA GPU (CUDA)"
    if "CoreMLExecutionProvider" in avail:
        return "Apple GPU / ANE (CoreML)"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="buffalo_l,buffalo_s")
    ap.add_argument("--devices", default="cpu,gpu")
    ap.add_argument("--video", type=Path)
    ap.add_argument("--lfw", action="store_true")
    ap.add_argument("--labeled-dir", type=Path)
    ap.add_argument("--adaface-ckpt")
    ap.add_argument("--max-frames", type=int, default=120)
    ap.add_argument("--max-faces", type=int, default=500)
    ap.add_argument("--lfw-base", type=Path, default=Path("data/lfw"))
    ap.add_argument("--out", default="results/models.json")
    args = ap.parse_args()

    if not (args.video or args.lfw or args.labeled_dir):
        raise SystemExit("need at least one of --video / --lfw / --labeled-dir")
    models = [m for m in args.models.split(",") if m.strip()]
    devices = [d for d in args.devices.split(",") if d.strip()]

    detector = Detector(device="gpu")
    report = {
        "machine": platform.platform(),
        "onnxruntime": ort.__version__,
        "ort_providers_available": list(ort.get_available_providers()),
        "gpu_name": _gpu_name(),
        "detector": {"pack": "buffalo_l", "backend": detector.actual_backend},
        "speed": {}, "accuracy": {"lfw": {}, "labeled_dir": {}},
    }
    try:
        import torch
        report["torch"] = torch.__version__
    except Exception:
        report["torch"] = None

    # Build recognizers per (model, device); record honest skips.
    recs = {}
    for model in models:
        for device in devices:
            try:
                recs[(model, device)] = build_recognizer(model, device, args.adaface_ckpt)
            except DeviceUnavailable as e:
                print(f"[{model}/{device}] skipped — {e}")

    # ---- Speed (+ CPU<->GPU parity) ----
    if args.video:
        crops, detect_ms = crops_from_video(detector, args.video, args.max_frames,
                                             args.max_faces)
        report["detector"]["detect_ms_mean"] = round(detect_ms, 2)
        report["detector"]["faces"] = len(crops)
        print(f"speed crops: {len(crops)} (detect {detect_ms:.1f} ms/frame)")
        embs_by = {}
        for model in models:
            report["speed"].setdefault(model, {})
            for device in devices:
                rec = recs.get((model, device))
                if rec is None:
                    continue
                stats, embs = measure_speed(rec, crops)
                report["speed"][model][device] = stats
                embs_by[(model, device)] = embs
                print(f"[{model}/{device}] {stats['embeds_per_s']} emb/s | "
                      f"{stats['per_embed_ms_mean']}ms | {stats['actual_backend']}")
            if (model, "cpu") in embs_by and (model, "gpu") in embs_by:
                p = parity(embs_by[(model, "cpu")], embs_by[(model, "gpu")])
                report["speed"][model]["parity_cpu_vs_gpu"] = p
                print(f"[{model}] cpu<->gpu cosine mean {p['cosine_mean']} "
                      f"min {p['cosine_min']}")

    def acc_rec(model):
        return recs.get((model, "gpu")) or recs.get((model, "cpu"))

    # ---- LFW accuracy ----
    if args.lfw:
        from lfw import load_pairs
        base, pairs, folds = load_pairs(args.lfw_base)
        crop_cache = {}
        for model in models:
            rec = acc_rec(model)
            if rec is None:
                continue
            print(f"[{model}] LFW: embedding {len(pairs)} pairs ...")
            m = lfw_metrics(detector, rec, base, pairs, folds, crop_cache)
            report["accuracy"]["lfw"][model] = m
            print(f"[{model}] LFW acc {m['accuracy']:.4f}±{m['accuracy_std']:.4f} "
                  f"AUC {m['auc']:.4f} TAR@FAR1e-3 {m['tar_at_far_1e-3']:.4f} "
                  f"(skipped {m['skipped_pairs']})")

    # ---- Labeled-folder accuracy + clustering ----
    if args.labeled_dir:
        crops, labels, names = load_labeled(detector, args.labeled_dir)
        print(f"labeled-dir: {len(crops)} faces over {len(names)} identities")
        for model in models:
            rec = acc_rec(model)
            if rec is None:
                continue
            m = labeled_metrics(rec, crops, labels)
            report["accuracy"]["labeled_dir"][model] = m
            print(f"[{model}] verify acc {m['verification']['accuracy']:.4f} | "
                  f"cluster F1 {m['clustering']['f1']:.4f} ARI "
                  f"{m['clustering']['ari']:.4f}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_run_models.py -q`
Expected: PASS (2 passed).

- [ ] **Step 5: Commit**

```bash
git add benchmarks/run_models.py benchmarks/tests/test_run_models.py
git commit -m "feat(bench): run_models orchestrator (speed + accuracy + parity)"
```

---

## Task 9: Comparison charts (`make_charts.py`)

**Files:**
- Modify: `benchmarks/make_charts.py`

- [ ] **Step 1: Inspect the existing chart entrypoint**

Run: `cd benchmarks && sed -n '1,40p' make_charts.py`
Expected: see how it loads `results/pipeline.json` and its `main()` / arg handling, so the new function follows the same style (matplotlib, save PNG to `results/`).

- [ ] **Step 2: Add a model-comparison chart function**

Add to `benchmarks/make_charts.py` (new function; wire into `main()` so
`python make_charts.py --models results/models.json` produces the PNG):

```python
def model_charts(models_json="results/models.json",
                 out="results/model_charts.png"):
    """Three panels from run_models.py output: embeds/s (model x device),
    LFW accuracy, and a speed-vs-accuracy scatter."""
    import json
    from pathlib import Path

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    rep = json.loads(Path(models_json).read_text())
    speed, lfw = rep.get("speed", {}), rep.get("accuracy", {}).get("lfw", {})
    models = list(speed.keys()) or list(lfw.keys())
    devices = sorted({d for m in speed.values() for d in m
                      if d != "parity_cpu_vs_gpu"})

    fig, ax = plt.subplots(1, 3, figsize=(16, 5))
    # Panel 1: throughput bars grouped by device
    x = np.arange(len(models))
    w = 0.8 / max(len(devices), 1)
    for i, dev in enumerate(devices):
        vals = [speed.get(m, {}).get(dev, {}).get("embeds_per_s", 0) for m in models]
        ax[0].bar(x + i * w, vals, w, label=dev)
    ax[0].set_xticks(x + w * (len(devices) - 1) / 2)
    ax[0].set_xticklabels(models, rotation=30, ha="right")
    ax[0].set_ylabel("embeds / s"); ax[0].set_title("Throughput"); ax[0].legend()

    # Panel 2: LFW accuracy bars
    accs = [lfw.get(m, {}).get("accuracy", 0) for m in models]
    ax[1].bar(models, accs, color="tab:green")
    ax[1].set_ylim(0, 1); ax[1].set_ylabel("LFW accuracy")
    ax[1].set_title("Accuracy"); ax[1].tick_params(axis="x", rotation=30)

    # Panel 3: speed vs accuracy scatter (fastest device per model)
    for m in models:
        devs = speed.get(m, {})
        best = max((d.get("embeds_per_s", 0) for k, d in devs.items()
                    if k != "parity_cpu_vs_gpu"), default=0)
        acc = lfw.get(m, {}).get("accuracy", 0)
        ax[2].scatter(best, acc); ax[2].annotate(m, (best, acc))
    ax[2].set_xlabel("embeds / s (best device)"); ax[2].set_ylabel("LFW accuracy")
    ax[2].set_title("Speed vs accuracy")

    fig.tight_layout()
    fig.savefig(out, dpi=120)
    print(f"wrote {out}")
```

Then wire it into `main()` with a branch that doesn't disturb the existing
pipeline-chart argparse. Add near the top of `main()`:

```python
import sys
if "--models" in sys.argv:
    i = sys.argv.index("--models")
    path = sys.argv[i + 1] if i + 1 < len(sys.argv) else "results/models.json"
    model_charts(path)
    return
```

- [ ] **Step 3: Smoke-test with a synthetic JSON**

Run:

```bash
cd benchmarks && . ../backend/.venv/bin/activate && python -c "
import json, pathlib
pathlib.Path('results').mkdir(exist_ok=True)
json.dump({'speed':{'buffalo_l':{'cpu':{'embeds_per_s':50},'gpu':{'embeds_per_s':120}},
                    'buffalo_s':{'cpu':{'embeds_per_s':90}}},
           'accuracy':{'lfw':{'buffalo_l':{'accuracy':0.99},'buffalo_s':{'accuracy':0.97}}}},
          open('results/models_demo.json','w'))
from make_charts import model_charts
model_charts('results/models_demo.json','results/model_charts_demo.png')
print('OK', pathlib.Path('results/model_charts_demo.png').exists())
"
```

Expected: `wrote results/model_charts_demo.png` then `OK True`.

- [ ] **Step 4: Commit**

```bash
git add benchmarks/make_charts.py
git commit -m "feat(bench): model-comparison charts (throughput, accuracy, scatter)"
```

---

## Task 10: Makefile target + README

**Files:**
- Modify: `Makefile`
- Modify: `benchmarks/README.md`

- [ ] **Step 1: Add the `bench-models` Make target**

In `Makefile`, add `bench-models` to the `.PHONY` line, then add this target after `bench-pipeline`:

```makefile
bench-models:   # usage: make bench-models MODELS=buffalo_l,buffalo_s DEVICES=cpu,gpu VIDEO=/path.mov LFW=1 LABELED_DIR=/dir ADAFACE_CKPT=/path.ckpt
	cd benchmarks && . ../backend/.venv/bin/activate && python run_models.py \
	  --models "$(or $(MODELS),buffalo_l,buffalo_s)" \
	  --devices "$(or $(DEVICES),cpu,gpu)" \
	  $(if $(VIDEO),--video $(VIDEO),) \
	  $(if $(LFW),--lfw,) \
	  $(if $(LABELED_DIR),--labeled-dir $(LABELED_DIR),) \
	  $(if $(ADAFACE_CKPT),--adaface-ckpt $(ADAFACE_CKPT),)
```

- [ ] **Step 2: Verify Make wiring (dry run)**

Run: `make -n bench-models MODELS=buffalo_l,buffalo_s DEVICES=cpu VIDEO=/tmp/x.mov LFW=1`
Expected: printed command contains `run_models.py --models buffalo_l,buffalo_s --devices cpu --video /tmp/x.mov --lfw` (and no `--labeled-dir`/`--adaface-ckpt`).

- [ ] **Step 3: Document in README**

Add a `## Model comparison` section to `benchmarks/README.md`:

```markdown
## Model comparison (`run_models.py`)

Compares recognition models — InsightFace packs (`buffalo_l`, `buffalo_s`,
`buffalo_m`, `buffalo_sc`, `antelopev2`; `arcface` aliases `buffalo_l`) and
AdaFace (`adaface_ir50` / `adaface_ir101`) — across CPU and the local GPU, on
both **speed** and **accuracy**. Detection/alignment is held constant
(buffalo_l RetinaFace) so the comparison isolates recognition.

    make bench-models MODELS=buffalo_l,buffalo_s,antelopev2 DEVICES=cpu,gpu \
        VIDEO=/path/to/video.mov LFW=1
    python make_charts.py --models results/models.json   # comparison PNG

- **Speed** needs `VIDEO=` (crops sampled from it). **Accuracy** needs `LFW=1`
  (auto-downloads LFW to `benchmarks/data/lfw/`) and/or `LABELED_DIR=` with a
  `person_X/*.jpg` layout. At least one source is required.
- **"CPU vs GPU" is detected per platform** and never hardcoded: InsightFace
  uses production's ONNX-EP preference (CUDA > TensorRT > ROCm > CoreML > CPU);
  AdaFace uses torch CUDA → MPS. A GPU request on a machine without one is
  skipped and logged. Results record `machine`/`gpu_name` so runs compare across
  machines.

### Per-platform install
- ONNX GPU: macOS uses CoreML from the default `onnxruntime` wheel; on
  Linux/Windows NVIDIA install `onnxruntime-gpu` instead.
- torch (AdaFace only): CUDA wheel on NVIDIA, default wheel on Apple Silicon
  (MPS), CPU wheel elsewhere — see `requirements.txt`.

### AdaFace weights
AdaFace checkpoints are not auto-downloaded (Google-Drive-hosted). Download one
from the AdaFace repo, then pass `ADAFACE_CKPT=/path/to/adaface_ir50_*.ckpt`.
Real face data and weights are never committed (gitignored).
```

Also update the top paragraph to mention `run_models.py` alongside
`run_clustering.py` and `run_pipeline.py`.

- [ ] **Step 4: Run the full benchmark test suite**

Run: `make test-benchmarks`
Expected: PASS — all new tests (`test_verification`, `test_lfw`, `test_model_adapters`, `test_detect`, `test_accuracy`, `test_run_models`) plus existing `test_datasets`/`test_metrics` green, no model/data downloads.

- [ ] **Step 5: Commit**

```bash
git add Makefile benchmarks/README.md
git commit -m "docs(bench): bench-models make target + README"
```

---

## Manual end-to-end verification (after all tasks)

These require downloaded models / data and a real machine; run what your environment supports:

- [ ] Speed + parity on a Mac: `make bench-models MODELS=buffalo_l,buffalo_s DEVICES=cpu,gpu VIDEO=/path/to/video.mov` → inspect `results/models.json` for per-device `embeds_per_s` and a `parity_cpu_vs_gpu` cosine near 1.0.
- [ ] LFW accuracy: add `LFW=1` → per-model `accuracy`/`auc`/`tar_at_far_1e-3` populated; published buffalo_l LFW accuracy is ~0.998, so a sane run lands high-0.99.
- [ ] AdaFace: with torch installed and a checkpoint, `MODELS=adaface_ir50 ADAFACE_CKPT=/path.ckpt DEVICES=cpu,gpu` runs and appears in the tables; on a no-GPU box the `gpu` row is skipped with a log line.
- [ ] Charts: `python make_charts.py --models results/models.json` → `results/model_charts.png` with three panels.
```
