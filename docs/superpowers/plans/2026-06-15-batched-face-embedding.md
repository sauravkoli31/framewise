# Batched Face Embedding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tensor-batch the ArcFace embedding in `DETECT_FACES` (one `embed_batch` per frame-chunk) instead of embedding one face at a time, landing on the remote-ML `process_frames` seam.

**Architecture:** Split embedding off detection/alignment. `FaceModel` loads a **detection-only** InsightFace app plus a separately-loaded recognition model whose ONNX **output batch dim is patched to dynamic** (so batched embed runs on CPU/CoreML/CUDA). `pipeline.process_frames(images)` detect+aligns a chunk and embeds all crops in one `embed_batch`; the `detect_faces` job streams detection frames through it in chunks of 16. Behavior-preserving: same `Face` rows.

**Tech Stack:** Python, NumPy, InsightFace (`ArcFaceONNX`), ONNX Runtime, `onnx` (graph edit), SQLAlchemy.

**Spec:** `docs/superpowers/specs/2026-06-15-batched-face-embedding-design.md`. The companion remote-ML spec edits are **already applied** (commit on master) — not part of this plan.

---

## File Structure

- `backend/pyproject.toml` — declare `onnx` in the `ml` extra (we now import it directly).
- `backend/framewise/faces/model.py` — `FaceModel`: detection-only app, `_load_recognition_dynbatch` helper, `embed_batch`, `embed` delegating to it.
- `backend/framewise/faces/pipeline.py` — `DetectedFace`, `detect_and_align`, `process_frames`, `process_frame` (thin wrapper). `FaceResult` unchanged.
- `backend/framewise/faces/handlers.py` — `detect_faces` processes detection frames in chunks of `DETECT_BATCH_FRAMES` via `process_frames`.
- `backend/tests/test_faces_pipeline.py` — add batch/detect-align tests (keep existing tests).

**Conventions:** backend tests run from `backend/` with the venv active (`pytest -q tests/<file>`); `make test-backend` runs the whole suite. Commit messages are plain (no co-author footers). Model-dependent tests use the existing `face_image` fixture + `fixtures/faces/` (buffalo_l is cached locally).

---

## Task 1: Declare `onnx` dependency

**Files:**
- Modify: `backend/pyproject.toml`

- [ ] **Step 1: Add `onnx` to the `ml` extra**

In `backend/pyproject.toml`, the `ml` optional-dependency list currently is:
```toml
ml = [
  "onnxruntime>=1.17",
  "insightface>=0.7",
  "opencv-python-headless>=4.8",
  "scikit-learn>=1.3",
]
```
Change it to add `onnx` (used directly by `faces/model.py` to patch the recognition output shape; previously only transitive via insightface):
```toml
ml = [
  "onnxruntime>=1.17",
  "onnx>=1.15",
  "insightface>=0.7",
  "opencv-python-headless>=4.8",
  "scikit-learn>=1.3",
]
```

- [ ] **Step 2: Verify onnx imports in the env**

Run: `cd backend && python -c "import onnx; print('onnx', onnx.__version__)"`
Expected: prints a version (already installed; the declaration just makes it explicit).

- [ ] **Step 3: Commit**

```bash
git add backend/pyproject.toml
git commit -m "build(faces): declare onnx in the ml extra (used by batched embed)"
```

---

## Task 2: `FaceModel.embed_batch` + dynamic-output recognition

**Files:**
- Modify: `backend/framewise/faces/model.py`
- Test: `backend/tests/test_faces_model.py` (add one test; keep existing)

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_faces_model.py`:
```python
def test_embed_batch_matches_single(face_image):
    """embed_batch returns (N,512) unit-norm rows and matches per-crop embed."""
    from framewise.faces.align import align_face
    model = get_model()
    img = cv2.imread(str(face_image("personA_1.jpg")))
    dets = model.detect(img)
    assert dets, "no face in fixture"
    crop = align_face(img, dets[0].landmarks)

    batch = model.embed_batch([crop, crop])
    assert batch.shape == (2, 512) and batch.dtype == np.float32
    assert abs(np.linalg.norm(batch[0]) - 1.0) < 1e-3
    # both rows identical (same crop) and equal to the single-crop path
    assert np.allclose(batch[0], batch[1], atol=1e-6)
    assert np.allclose(batch[0], model.embed(crop), atol=1e-5)
    # empty input -> (0, 512)
    assert model.embed_batch([]).shape == (0, 512)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && pytest -q tests/test_faces_model.py::test_embed_batch_matches_single`
Expected: FAIL with `AttributeError: 'FaceModel' object has no attribute 'embed_batch'`.

- [ ] **Step 3: Add the dynamic-output loader (module-level helper)**

In `backend/framewise/faces/model.py`, add this function just above the `FaceModel` class:
```python
def _load_recognition_dynbatch(providers: list[str], ctx_id: int):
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

    model_dir = os.path.expanduser("~/.insightface/models/buffalo_l")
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
```

- [ ] **Step 4: Switch `FaceModel` to a detection-only app + the dyn-batch recognizer, and add `embed_batch`**

In `backend/framewise/faces/model.py`, replace the current `FaceModel.__init__` body (the `self._app = FaceAnalysis(...)` / `prepare` / `self._rec = ...` lines) with:
```python
    def __init__(self) -> None:
        import onnxruntime as ort
        from insightface.app import FaceAnalysis

        available = set(ort.get_available_providers())
        providers = select_providers(available)
        self.providers = providers
        # ctx_id MUST be >= 0 to keep a GPU provider (insightface prepare(ctx_id<0)
        # force-resets every session to CPU). Use -1 only when CPU leads.
        ctx_id = -1 if providers[0] == "CPUExecutionProvider" else 0
        # Detection-only: a full FaceAnalysis app would also run ArcFace recognition
        # per face inside .get() (batch=1), defeating the batched embed below.
        self._app = FaceAnalysis(name="buffalo_l", allowed_modules=["detection"],
                                 providers=providers)
        self._app.prepare(ctx_id=ctx_id, det_size=(640, 640))
        self._rec = _load_recognition_dynbatch(providers, ctx_id)
```

Then replace the existing `embed` method with `embed_batch` + a delegating `embed`:
```python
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
```

(Leave `detect`, `Detection`, `select_providers`, `provider_info`, `get_model` unchanged. The `from framewise.contracts.embeddings import l2_normalize` import may now be unused — remove it if so to keep the file clean.)

- [ ] **Step 5: Run the new test + the model regression tests**

Run: `cd backend && pytest -q tests/test_faces_model.py`
Expected: PASS — `test_embed_batch_matches_single`, `test_detects_a_face_and_embeds`, `test_embed_separates_identities` all green. (First run may download buffalo_l if not cached.)

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/faces/model.py backend/tests/test_faces_model.py
git commit -m "feat(faces): FaceModel.embed_batch with dynamic-output recognition; detection-only app"
```

---

## Task 3: `detect_and_align` + `process_frames` in the pipeline

**Files:**
- Modify: `backend/framewise/faces/pipeline.py`
- Test: `backend/tests/test_faces_pipeline.py` (add tests; keep existing)

- [ ] **Step 1: Write the failing tests**

Append to `backend/tests/test_faces_pipeline.py`:
```python
def test_detect_and_align_has_no_embedding(face_image):
    from framewise.faces.pipeline import detect_and_align, DetectedFace
    img = cv2.imread(str(face_image("personA_1.jpg")))
    faces = detect_and_align(img)
    assert faces and isinstance(faces[0], DetectedFace)
    assert faces[0].aligned.shape == (112, 112, 3)
    assert not hasattr(faces[0], "embedding")
    # same faces as the full pipeline
    assert len(faces) == len(process_frame(img))


def test_process_frames_matches_per_frame(face_image):
    from framewise.faces.pipeline import process_frames
    img = cv2.imread(str(face_image("personA_1.jpg")))
    blank = np.zeros_like(img)
    batched = process_frames([img, blank, img])
    assert len(batched) == 3
    assert batched[1] == []                      # no faces in a blank frame
    single = process_frame(img)
    assert len(batched[0]) == len(single)
    assert np.allclose(batched[0][0].embedding, single[0].embedding, atol=1e-5)
    assert process_frames([]) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && pytest -q tests/test_faces_pipeline.py::test_detect_and_align_has_no_embedding tests/test_faces_pipeline.py::test_process_frames_matches_per_frame`
Expected: FAIL with `ImportError: cannot import name 'detect_and_align'` (and `process_frames`).

- [ ] **Step 3: Rewrite `pipeline.py`**

Replace the entire contents of `backend/framewise/faces/pipeline.py` with:
```python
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


def detect_and_align(img_bgr: np.ndarray) -> list[DetectedFace]:
    """Detect -> align -> quality-gate every face in a frame (no embedding)."""
    model = get_model()
    out: list[DetectedFace] = []
    for d in model.detect(img_bgr):
        aligned = align_face(img_bgr, d.landmarks)
        flags = quality_flags(d.det_score, d.bbox, aligned, d.landmarks)
        out.append(DetectedFace(bbox=d.bbox, det_score=d.det_score,
                                landmarks=d.landmarks, aligned=aligned, flags=flags))
    return out


def process_frames(images: list[np.ndarray]) -> list[list[FaceResult]]:
    """Detect+align every image, embed ALL aligned crops across the batch in one
    tensor-batched call, then regroup into one list[FaceResult] per input image
    (preserving per-frame order)."""
    model = get_model()
    per_image = [detect_and_align(img) for img in images]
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
```

- [ ] **Step 4: Run the new tests + the pipeline regression tests**

Run: `cd backend && pytest -q tests/test_faces_pipeline.py`
Expected: PASS — the 2 new tests plus existing `test_process_frame_returns_aligned_embedded_faces` and `test_same_person_closer_than_different`.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/pipeline.py backend/tests/test_faces_pipeline.py
git commit -m "feat(faces): detect_and_align + batched process_frames; process_frame delegates"
```

---

## Task 4: Chunked batched `detect_faces` job

**Files:**
- Modify: `backend/framewise/faces/handlers.py`
- Test: `backend/tests/test_faces_handlers.py` (existing e2e is the regression guard)

- [ ] **Step 1: Confirm the regression guard runs today (baseline)**

Run: `cd backend && pytest -q tests/test_faces_handlers.py`
Expected: PASS (current per-face implementation). This is the behavior the chunked version must preserve.

- [ ] **Step 2: Rewrite the import and the `detect_faces` body**

In `backend/framewise/faces/handlers.py`:

(a) Change the pipeline import near the top from:
```python
from framewise.faces.pipeline import process_frame
```
to:
```python
from framewise.faces.pipeline import process_frames
```

(b) Add a module constant just below `DATA_DIR: Path = get_settings().data_dir`:
```python
# Detection frames per embed batch. Named to match the remote-ML spec's planned
# ml.batch_size; this is a plain constant until that config lands.
DETECT_BATCH_FRAMES = 16
```

(c) Replace the per-frame loop inside `detect_faces` (the
`for fr in frames: ... for idx, r in enumerate(process_frame(img)): ...` block)
with this chunked version (everything else in the function — the `delete(Face)`,
the `frames = ...` query, and the `assign_online`/`RECLUSTER` tail — stays
exactly as is):
```python
        for start in range(0, len(frames), DETECT_BATCH_FRAMES):
            chunk = frames[start:start + DETECT_BATCH_FRAMES]
            images, used = [], []
            for fr in chunk:
                img_path = artifact_path(DATA_DIR, ArtifactKind.DETECTION, fr.image_sha)
                img = cv2.imread(str(img_path))
                if img is None:
                    continue
                images.append(img)
                used.append(fr)
            for fr, faces in zip(used, process_frames(images)):
                for idx, r in enumerate(faces):
                    ok, buf = cv2.imencode(".jpg", r.aligned)
                    if not ok:
                        continue
                    crop_sha = save_image_bytes(DATA_DIR, ArtifactKind.CROP, buf.tobytes())
                    s.add(Face(
                        video_id=v.id,
                        frame_id=fr.id,
                        det_index=idx,
                        bbox=json.dumps([float(x) for x in r.bbox]),
                        det_score=float(r.det_score),
                        crop_sha=crop_sha,
                        embedding=pack_embedding(r.embedding),
                        quality_flags=int(r.flags),
                        aligned=True,
                    ))
                    face_count += 1
```

Per-frame `det_index` (enumerate within each frame's faces) and the
`uq_faces_natural(video_id, frame_id, det_index)` constraint are preserved —
each frame still numbers its own faces from 0.

- [ ] **Step 3: Run the handler regression + integration tests**

Run: `cd backend && pytest -q tests/test_faces_handlers.py tests/test_pipeline_integration.py`
Expected: PASS — same `Face` rows (≥1 face, 512×4-byte embeddings, crop artifact, video `READY`) as before, now produced via chunked batched embedding.

- [ ] **Step 4: Commit**

```bash
git add backend/framewise/faces/handlers.py
git commit -m "feat(faces): batch DETECT_FACES embedding in chunks of 16 frames"
```

---

## Task 5: Full backend suite green

**Files:** none (verification)

- [ ] **Step 1: Run the whole backend suite**

Run: `make test-backend`
Expected: PASS — the new tests plus every existing face/handler/pipeline/golden-path test. In particular `test_faces_recluster_realdata.py`, `test_golden_path.py`, and `test_worker_handlers.py` must stay green (they exercise `process_frame` / the `DETECT_FACES` job end-to-end).

- [ ] **Step 2: If any DeprecationWarning-as-error trips from `onnx`/`onnxruntime`**

The backend pytest config sets `filterwarnings = ["error::DeprecationWarning"]`. The new `onnx.load` / `InferenceSession(bytes)` path is not expected to emit one (the `{1,512}`→`{N,512}` mismatch is an ORT *log*, not a Python warning). If a `DeprecationWarning` does surface and fails a test, scope an ignore in `backend/pyproject.toml` `filterwarnings` for that specific message (do **not** broaden to all warnings), and note it. Otherwise skip this step.

- [ ] **Step 3: Final commit (only if Step 2 changed anything)**

```bash
git add backend/pyproject.toml
git commit -m "test(faces): scope onnx deprecation warning filter"
```

---

## Manual verification (optional, after all tasks)

- [ ] Run the app's processing on a real video and confirm faces still detect/cluster (the golden path covers this in CI; this is a real-instance smoke). Embedding now happens in batches of up to 16 frames' worth of crops per call.
