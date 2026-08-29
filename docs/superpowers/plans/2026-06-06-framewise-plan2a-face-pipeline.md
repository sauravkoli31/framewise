# Framewise — Plan 2a: Face Detection + Embedding Pipeline

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** For every video, detect faces in its sampled detection frames, align + quality-gate them, compute L2-normalized ArcFace embeddings, and store `faces` rows — the raw material the clustering/review pipeline (Plan 2b) turns into named people.

**Architecture:** A new `framewise.faces` package wrapping InsightFace `buffalo_l` (RetinaFace detector + ArcFace embedder) on ONNX Runtime (CPU). A `DETECT_FACES` job handler runs per video: for each `detection_frames` row (produced by Plan 1), it detects faces, aligns each to 112×112 via the 5 landmarks, applies quality gates, embeds, and stores a `Face` row with the embedding (via the Plan-0 `pack_embedding`/`l2_normalize` helpers) and a content-addressed crop. `SAMPLE_FRAMES` is changed to enqueue `DETECT_FACES`. Clustering/identity is **out of scope** here (Plan 2b) — faces land with `cluster_id=NULL, person_id=NULL`.

**Tech Stack:** Python 3.12; `insightface` + `onnxruntime` (CPU) + `opencv-python-headless` + `numpy` (all installed). Models: `buffalo_l` (downloaded once to `~/.insightface` on first use; baked into the Docker image in a later plan). Builds on Plan 0 contracts (`faces`/`detection_frames` models, `pack_embedding`/`unpack_embedding`/`l2_normalize`, `QualityFlag`, `ArtifactKind`/`artifact_path`, the worker registry, `Session(bind=ctx["conn"])` + `_video_txn` pattern) and Plan 1 (`media/artifacts.save_image_bytes`, `detection_frames`).

**Prerequisites:** Plans 0 + 1 merged to master + green. ML stack installed (`onnxruntime`, `insightface`, `opencv-python-headless`, `scikit-learn`). `ffmpeg` on PATH. Network available for the one-time model download. Work from repo root; `cd backend && . .venv/bin/activate`.

**Carried decisions / risks the build must resolve:**
- The installed `insightface` is **1.0.1** (verify `from insightface.app import FaceAnalysis` and the detection API in Task 2; adapt if the 1.x API differs from the classic 0.7.x `FaceAnalysis.get()` shape).
- **Embeddings are L2-normalized** (`l2_normalize`) before storage so cosine == dot (Plan 2b relies on this).
- **Quality gates** (Plan-0 `QualityFlag`): `det_score < 0.65 → LOW_DET`; min bbox short side `< 50px → SMALL`; blur var-of-Laplacian on the aligned 112×112 crop `< 60 → BLURRY`; `|yaw| > 35° → BAD_POSE`. A face is stored regardless, but `quality_flags != 0` means it may **join** a cluster later but never **seed/represent** one (enforced in Plan 2b).
- **Face crops** are content-addressed JPEGs under `ArtifactKind.CROP` via `save_image_bytes` (reused).
- The model wrapper is a **process-singleton** loaded lazily (like the worker's other heavy resources); tests use a session-scoped fixture so the model loads once.
- Detection runs **CPU-only** (`providers=["CPUExecutionProvider"]`), ONNX intra-op threads pinned to physical cores.

---

## File Structure

```
backend/framewise/faces/
  __init__.py
  model.py        # FaceModel singleton: detect(img)->[Detection], embed(aligned)->vec
  align.py        # align_face(img, landmarks)->112x112 aligned crop (similarity transform)
  quality.py      # quality_flags(det_score, bbox, aligned_crop, landmarks)->QualityFlag
  pipeline.py     # process_frame(img)->[FaceResult]  (detect+align+quality+embed, pure)
  handlers.py     # DETECT_FACES handler; registers on import
backend/framewise/media/handlers.py   # MODIFY: SAMPLE_FRAMES enqueues DETECT_FACES
backend/framewise/worker/__main__.py  # MODIFY: import faces.handlers
backend/pyproject.toml                # MODIFY: add ML deps to a [project.optional-dependencies] ml group
fixtures/faces/                       # real-face test images + labels (Task 1)
backend/tests/
  conftest.py            # MODIFY: face_image fixture
  test_faces_model.py  test_faces_align.py  test_faces_quality.py
  test_faces_pipeline.py  test_faces_handlers.py
```

---

## Task 1: Real-face test fixtures

> **DECISION REQUIRED before building** (flagged to the user): detection/embedding tests need real faces. Use **synthetic GAN faces from a CC0/public-domain source** committed under `fixtures/faces/` — e.g. images explicitly released CC0, or US-government public-domain portraits. Do NOT commit team selfies or scraped celebrity images. The set must contain **≥2 distinct identities, ≥2 images each** (for the embedding same/different-person sanity test in Task 5), each a clear frontal-ish face, ≤ ~200 KB.

**Files:**
- Create: `fixtures/faces/<identity>_<n>.jpg` (≥4 images) + `fixtures/faces/labels.json`
- Modify: `backend/tests/conftest.py` (add `face_image` fixture)
- Create: `backend/tests/test_faces_fixtures.py`

- [ ] **Step 1: Obtain the images** — place ≥4 license-clean real-face JPEGs under `fixtures/faces/` named `personA_1.jpg`, `personA_2.jpg`, `personB_1.jpg`, `personB_2.jpg`. Create `fixtures/faces/labels.json`:

```json
[
  {"file": "personA_1.jpg", "identity": "A"},
  {"file": "personA_2.jpg", "identity": "A"},
  {"file": "personB_1.jpg", "identity": "B"},
  {"file": "personB_2.jpg", "identity": "B"}
]
```
Record provenance + license in `fixtures/faces/SOURCES.md`.

- [ ] **Step 2: Add the `face_image` fixture** to `backend/tests/conftest.py` (append):

```python
@pytest.fixture()
def faces_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "fixtures" / "faces"


@pytest.fixture()
def face_image(faces_dir):
    """Factory returning the path to a named fixture face image."""
    def _get(name: str) -> Path:
        p = faces_dir / name
        if not p.exists():
            pytest.skip(f"face fixture {name} not present")
        return p
    return _get
```

- [ ] **Step 3: Fixture presence test** — `backend/tests/test_faces_fixtures.py`:

```python
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "fixtures" / "faces"


def test_face_labels_present():
    labels = json.loads((ROOT / "labels.json").read_text())
    ids = {r["identity"] for r in labels}
    assert len(ids) >= 2
    assert all((ROOT / r["file"]).exists() for r in labels)
    # at least 2 images per identity
    counts = {}
    for r in labels:
        counts[r["identity"]] = counts.get(r["identity"], 0) + 1
    assert all(c >= 2 for c in counts.values())
```

- [ ] **Step 4: Run + commit**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_fixtures.py -v` → PASS.
```bash
git add fixtures/faces backend/tests/conftest.py backend/tests/test_faces_fixtures.py
git commit -m "test(faces): license-clean real-face fixtures + face_image fixture"
```

---

## Task 2: Add ML dependencies

**Files:**
- Modify: `backend/pyproject.toml`

- [ ] **Step 1: Add an `ml` optional-dependency group** to `backend/pyproject.toml` (the heavy ML deps are separate from the base API so the api-only image stays slim):

```toml
[project.optional-dependencies]
# (existing dev group stays as-is)
ml = [
  "onnxruntime>=1.17",
  "insightface>=0.7",
  "opencv-python-headless>=4.8",
  "scikit-learn>=1.3",
]
```

- [ ] **Step 2: Install + verify the InsightFace API** (the installed version is 1.0.1 — confirm the import path and detection call shape):

Run:
```bash
cd backend && . .venv/bin/activate && uv pip install -e ".[dev,ml]" && \
python -c "from insightface.app import FaceAnalysis; import onnxruntime, cv2, sklearn.cluster; print('insightface OK', 'HDBSCAN' in dir(sklearn.cluster))"
```
Expected: prints `insightface OK True`. If `from insightface.app import FaceAnalysis` fails, inspect `python -c "import insightface; print(insightface.__version__, dir(insightface))"` and adjust Task 3's imports to the actual 1.x API (the model wrapper isolates this).

- [ ] **Step 3: Commit**

```bash
git add backend/pyproject.toml
git commit -m "build(faces): add ml optional-dependency group (onnxruntime/insightface/opencv/sklearn)"
```

---

## Task 3: Face model wrapper (`faces/model.py`)

**Files:**
- Create: `backend/framewise/faces/__init__.py` (empty), `backend/framewise/faces/model.py`
- Create: `backend/tests/test_faces_model.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_model.py`

```python
import numpy as np
import cv2
from framewise.faces.model import get_model, Detection


def test_detects_a_face_and_embeds(face_image):
    img = cv2.imread(str(face_image("personA_1.jpg")))
    model = get_model()
    dets = model.detect(img)
    assert len(dets) >= 1
    d = dets[0]
    assert isinstance(d, Detection)
    assert d.bbox.shape == (4,) and d.landmarks.shape == (5, 2)
    assert 0.0 <= d.det_score <= 1.0
    # embed an aligned 112x112 BGR crop -> unit-norm 512-vec
    aligned = np.zeros((112, 112, 3), dtype=np.uint8)
    vec = model.embed(aligned)
    assert vec.shape == (512,) and vec.dtype == np.float32
    assert abs(np.linalg.norm(vec) - 1.0) < 1e-3
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_faces_model.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement** — `backend/framewise/faces/model.py` (uses the InsightFace `buffalo_l` pack; the detector returns bbox+kps+score, the recognition model embeds an aligned crop). Adjust to the actual installed API if Task 2 Step 2 revealed differences:

```python
import os
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from framewise.contracts.embeddings import l2_normalize

_NUM_THREADS = max(1, (os.cpu_count() or 2))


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
        """Embed an already-aligned 112x112 BGR crop -> L2-normalized float32[512]."""
        feat = self._rec.get_feat(aligned_bgr_112)  # (1,512) or (512,)
        vec = np.asarray(feat, dtype=np.float32).reshape(-1)
        return l2_normalize(vec)


@lru_cache(maxsize=1)
def get_model() -> FaceModel:
    return FaceModel()
```

- [ ] **Step 4: Run to verify pass** (first run downloads buffalo_l — may take a minute)

Run: `pytest tests/test_faces_model.py -v`
Expected: PASS. If `models["recognition"]` / `get_feat` differs in insightface 1.x, adapt: the recognition model exposes a method to embed an aligned crop; find it via `dir(self._app.models["recognition"])` and keep the `embed(aligned)->unit-norm 512` contract identical.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/__init__.py backend/framewise/faces/model.py backend/tests/test_faces_model.py
git commit -m "feat(faces): buffalo_l model wrapper (detect + embed, CPU ONNX)"
```

---

## Task 4: Landmark alignment (`faces/align.py`)

**Files:**
- Create: `backend/framewise/faces/align.py`
- Create: `backend/tests/test_faces_align.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_align.py`

```python
import numpy as np
from framewise.faces.align import align_face, ARCFACE_DST


def test_align_outputs_112_and_is_deterministic():
    img = np.full((300, 300, 3), 127, dtype=np.uint8)
    # synthetic landmarks roughly matching a centered face
    lmk = np.array([[110, 130], [190, 130], [150, 170],
                    [120, 210], [180, 210]], dtype=np.float32)
    a = align_face(img, lmk)
    assert a.shape == (112, 112, 3) and a.dtype == np.uint8
    b = align_face(img, lmk)
    assert np.array_equal(a, b)            # deterministic


def test_dst_template_is_5x2():
    assert ARCFACE_DST.shape == (5, 2)
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_faces_align.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/faces/align.py` (the standard ArcFace 112×112 5-point template + similarity transform via OpenCV):

```python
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
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_faces_align.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/align.py backend/tests/test_faces_align.py
git commit -m "feat(faces): 5-landmark similarity alignment to 112x112"
```

---

## Task 5: Quality gates (`faces/quality.py`)

**Files:**
- Create: `backend/framewise/faces/quality.py`
- Create: `backend/tests/test_faces_quality.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_quality.py`

```python
import numpy as np
from framewise.faces.quality import quality_flags
from framewise.contracts.enums import QualityFlag


def _sharp_crop():
    rng = np.random.RandomState(0)
    return rng.randint(0, 255, (112, 112, 3), dtype=np.uint8)  # high-variance => sharp


def _blurry_crop():
    return np.full((112, 112, 3), 127, dtype=np.uint8)         # flat => blurry


def test_good_face_has_no_flags():
    bbox = np.array([0, 0, 120, 120], dtype=np.float32)
    lmk = np.array([[38, 51], [73, 51], [56, 71], [41, 92], [70, 92]], dtype=np.float32)
    assert quality_flags(0.9, bbox, _sharp_crop(), lmk) == QualityFlag.NONE


def test_low_det_small_and_blurry_flagged():
    small_bbox = np.array([0, 0, 30, 30], dtype=np.float32)
    lmk = np.array([[38, 51], [73, 51], [56, 71], [41, 92], [70, 92]], dtype=np.float32)
    f = quality_flags(0.4, small_bbox, _blurry_crop(), lmk)
    assert f & QualityFlag.LOW_DET
    assert f & QualityFlag.SMALL
    assert f & QualityFlag.BLURRY
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_faces_quality.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/faces/quality.py`:

```python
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
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_faces_quality.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/quality.py backend/tests/test_faces_quality.py
git commit -m "feat(faces): quality gates (det/size/blur/pose -> QualityFlag)"
```

---

## Task 6: Frame pipeline (`faces/pipeline.py`) + real-data embedding sanity

**Files:**
- Create: `backend/framewise/faces/pipeline.py`
- Create: `backend/tests/test_faces_pipeline.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_pipeline.py` (this is the real-data sanity that synthetic embeddings can't give: same person embeds closer than different people)

```python
import json
import cv2
import numpy as np
from pathlib import Path
from framewise.faces.pipeline import process_frame, FaceResult

ROOT = Path(__file__).resolve().parents[2] / "fixtures" / "faces"


def _embed_first_face(name: str) -> np.ndarray:
    img = cv2.imread(str(ROOT / name))
    results = process_frame(img)
    assert results, f"no face found in {name}"
    return results[0].embedding


def test_process_frame_returns_aligned_embedded_faces(face_image):
    img = cv2.imread(str(face_image("personA_1.jpg")))
    results = process_frame(img)
    assert len(results) >= 1
    r = results[0]
    assert isinstance(r, FaceResult)
    assert r.embedding.shape == (512,)
    assert r.aligned.shape == (112, 112, 3)
    assert abs(np.linalg.norm(r.embedding) - 1.0) < 1e-3


def test_same_person_closer_than_different(face_image):
    a1 = _embed_first_face("personA_1.jpg")
    a2 = _embed_first_face("personA_2.jpg")
    b1 = _embed_first_face("personB_1.jpg")
    same = float(np.dot(a1, a2))         # cosine (unit vectors)
    diff = float(np.dot(a1, b1))
    assert same > diff
    assert same > 0.3                    # same-person ArcFace cosine floor
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_faces_pipeline.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/faces/pipeline.py`:

```python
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
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_faces_pipeline.py -v`
Expected: PASS. If `same > 0.3` fails, the alignment landmark order is wrong (the single most likely bug) — verify the model's `kps` order matches `ARCFACE_DST` (left-eye, right-eye, nose, left-mouth, right-mouth).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/pipeline.py backend/tests/test_faces_pipeline.py
git commit -m "feat(faces): per-frame detect+align+quality+embed pipeline (+real-data sanity)"
```

---

## Task 7: DETECT_FACES handler + wire into pipeline

**Files:**
- Create: `backend/framewise/faces/handlers.py`
- Modify: `backend/framewise/media/handlers.py` (SAMPLE_FRAMES enqueues DETECT_FACES; status → detecting)
- Modify: `backend/framewise/worker/__main__.py` (import faces.handlers)
- Create: `backend/tests/test_faces_handlers.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_handlers.py` (uses a generated video whose frames contain a real face: paste a fixture face into a generated clip)

```python
import shutil, subprocess
import cv2
import numpy as np
from pathlib import Path
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face
from framewise.contracts.enums import JobType, VideoStatus
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
import framewise.media.handlers  # noqa: F401
import framewise.faces.handlers as FH  # noqa: F401

FACES = Path(__file__).resolve().parents[2] / "fixtures" / "faces"


def _face_clip(dst: Path):
    # build a 2s clip from a still face image so detection frames contain a face
    img = FACES / "personA_1.jpg"
    if not img.exists():
        import pytest; pytest.skip("face fixture missing")
    ff = shutil.which("ffmpeg")
    subprocess.run([ff, "-y", "-loop", "1", "-i", str(img), "-t", "2",
                    "-r", "10", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-vf", "scale=640:640", str(dst)], check=True, capture_output=True)


def _drain(eng):
    with eng.connect() as conn:
        for _ in range(500):
            if not run_once(conn, "w1"):
                break


def test_detect_faces_stores_faces_with_embeddings(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setattr("framewise.media.handlers.DATA_DIR", data)
    monkeypatch.setattr(FH, "DATA_DIR", data)
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    srcdir = tmp_path / "media"; srcdir.mkdir()
    _face_clip(srcdir / "face.mp4")
    with Session() as s:
        src = Source(label="m", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()
    _drain(eng)
    with Session() as s:
        v = s.scalar(select(Video))
        assert v.status == VideoStatus.READY.value
        faces = list(s.scalars(select(Face)))
        assert len(faces) >= 1
        f = faces[0]
        assert f.embedding is not None and len(f.embedding) == 512 * 4  # float32[512] bytes
        assert f.crop_sha and artifact_path(data, ArtifactKind.CROP, f.crop_sha).exists()
        assert f.cluster_id is None and f.person_id is None  # clustering is Plan 2b
        assert s.scalar(select(func.count()).select_from(Face)) == len(faces)
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_faces_handlers.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/faces/handlers.py`:

```python
import json
from pathlib import Path

import cv2

from framewise.config import get_settings
from framewise.contracts.embeddings import pack_embedding
from framewise.contracts.enums import JobType, VideoStatus
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import DetectionFrame, Face
from framewise.faces.pipeline import process_frame
from framewise.media.artifacts import save_image_bytes
from framewise.media.handlers import _video_txn
from framewise.worker.registry import register
from sqlalchemy import select

DATA_DIR = get_settings().data_dir


@register(JobType.DETECT_FACES)
def detect_faces(payload, ctx):
    with _video_txn(ctx, payload["video_id"]) as (s, v):
        frames = list(s.scalars(
            select(DetectionFrame).where(DetectionFrame.video_id == v.id)))
        for fr in frames:
            img_path = artifact_path(DATA_DIR, ArtifactKind.DETECTION, fr.image_sha)
            img = cv2.imread(str(img_path))
            if img is None:
                continue
            for idx, r in enumerate(process_frame(img)):
                ok, buf = cv2.imencode(".jpg", r.aligned)
                crop_sha = save_image_bytes(DATA_DIR, ArtifactKind.CROP, buf.tobytes())
                s.add(Face(
                    video_id=v.id, frame_id=fr.id, det_index=idx,
                    bbox=json.dumps([float(x) for x in r.bbox]),
                    det_score=float(r.det_score), crop_sha=crop_sha,
                    embedding=pack_embedding(r.embedding),
                    quality_flags=int(r.flags), aligned=True,
                ))
        # Plan 2a terminal: faces are stored unclustered. Plan 2b enqueues
        # RECLUSTER here and moves READY to after clustering.
        v.status = VideoStatus.READY.value
```

- [ ] **Step 4: Change `SAMPLE_FRAMES` to enqueue `DETECT_FACES`** — in `backend/framewise/media/handlers.py`, replace the terminal block of `sample_frames_video`:

```python
        # Frames sampled; hand off to face detection (Plan 2a).
        v.status = VideoStatus.DETECTING.value
        q.enqueue(s, JobType.DETECT_FACES, {"video_id": v.id}, priority=40)
```
(remove the old `v.status = VideoStatus.READY.value` line there).

- [ ] **Step 5: Wire the handler into the worker** — in `backend/framewise/worker/__main__.py` add:

```python
from framewise.faces import handlers as faces_handlers  # noqa: F401 (registers DETECT_FACES)
```

- [ ] **Step 6: Run to verify pass + full suite**

Run: `pytest tests/test_faces_handlers.py -v` then `pytest -q`
Expected: the face clip yields ≥1 stored Face with an embedding + crop; video READY; full suite green (the Plan-1 `test_pipeline_integration` now goes through DETECT_FACES too — confirm it still reaches READY; clips without faces just produce 0 faces and still reach READY).

- [ ] **Step 7: Commit**

```bash
git add backend/framewise/faces/handlers.py backend/framewise/media/handlers.py backend/framewise/worker/__main__.py backend/tests/test_faces_handlers.py
git commit -m "feat(faces): DETECT_FACES handler; SAMPLE_FRAMES now enqueues it"
```

---

## Task 8: Update handoff doc

**Files:**
- Modify: `docs/superpowers/plans/phase-0-handoff.md`

- [ ] **Step 1:** Under "Agent B — faces", note Plan 2a delivered: the buffalo_l model wrapper, alignment, quality gates, the per-frame pipeline (with a real-data same/different-person sanity test), and the `DETECT_FACES` handler that stores unclustered `faces` rows. Note remaining for Plan 2b: online k-NN assignment to person medoids, batch HDBSCAN reconciliation (face-as-identity, must-link/cannot-link), calibration/self-tuning, the centroid cache + similarity ownership, the review-action operations + API, and changing `DETECT_FACES` to enqueue `RECLUSTER` (moving READY to after clustering). Also: the `DBWriter` bulk-write path should be adopted for face-batch inserts at scale.

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/plans/phase-0-handoff.md
git commit -m "docs: mark Plan 2a (face pipeline) delivered in handoff"
```

---

## Self-Review

**Spec coverage (Plan 2a = spec §7 detect/align/quality/embed portion):**
- buffalo_l (RetinaFace + ArcFace) via ONNX CPU → Task 3 ✓
- 5-landmark alignment to 112×112 → Task 4 ✓
- Quality gates (det/size/blur/pose → QualityFlag) → Task 5 ✓
- L2-normalized embeddings (reuse `l2_normalize`/`pack_embedding`) → Tasks 3,6,7 ✓
- DETECT_FACES handler storing faces + content-addressed crops; SAMPLE_FRAMES enqueues it → Task 7 ✓
- Real-data sanity (same > different person) — the test synthetic embeddings can't provide → Task 6 ✓
- Real-face fixtures (license-clean) → Task 1 ✓

**Deferred to Plan 2b (documented):** online assignment, batch HDBSCAN reconciliation, calibration/self-tuning, medoids + centroid cache, merge/split/eject/name + review API, RECLUSTER, DBWriter bulk path.

**Placeholder scan:** code is concrete. The one explicit unknown — the insightface 1.x API surface — is isolated to `model.py` and Task 2 Step 2 verifies it before Task 3; the `embed(aligned)->unit-norm 512` and `detect(img)->[Detection]` contracts are frozen so downstream tasks don't depend on the library internals.

**Type consistency:** `Detection(bbox,landmarks,det_score)`, `FaceResult(bbox,det_score,landmarks,aligned,embedding,flags)`, `get_model()`, `align_face(img,landmarks)`, `quality_flags(det_score,bbox,aligned,landmarks)`, `process_frame(img)->[FaceResult]`, `pack_embedding`/`l2_normalize`, `ArtifactKind.CROP`/`DETECTION`, and the `Face` columns (`video_id,frame_id,det_index,bbox,det_score,crop_sha,embedding,quality_flags,aligned,cluster_id,person_id`) are consistent across tasks and match the Plan-0 frozen schema. `_video_txn` is reused from media/handlers for failed-status propagation.
