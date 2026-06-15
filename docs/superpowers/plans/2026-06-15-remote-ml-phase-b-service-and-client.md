# Remote ML — Phase B: ML Service + RemoteBackend Client Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stand up the stateless remote ML FastAPI service (`framewise.mlservice`) wrapping the local face pipeline, plus a `RemoteBackend` HTTP client implementing the `InferenceBackend` seam, proven equivalent to `LocalBackend` by a parity test.

**Architecture:** `framewise/mlservice/app.py` exposes `POST /v1/process-frames` (bearer), `GET /v1/hardware` (bearer), `GET /healthz` (open). It decodes uploaded JPEG frames → `pipeline.process_frames` → JSON aligned to input order (embedding = base64 of `pack_embedding`, aligned_crop = base64 JPEG). `RemoteBackend` (in `faces/inference.py`) JPEG-encodes frames, POSTs them, maps the response back to `list[list[FaceResult]]`, and raises `RemoteUnavailable` on infra failures (connect/timeout/5xx) while letting genuine 4xx errors propagate. A parity test wires `RemoteBackend` to the in-process service via httpx `ASGITransport` and asserts byte-equivalence with `LocalBackend`.

**Tech Stack:** FastAPI, httpx (incl. `ASGITransport`, `MockTransport`), OpenCV, NumPy, pytest.

**Spec:** `docs/superpowers/specs/2026-06-14-remote-ml-processing-design.md` — "The remote ML service" + "RemoteBackend". Config/DB toggle is Phase C; failure-handling worker wiring is Phase D. This phase adds the env fields the service/client need and the `RemoteUnavailable` type (consumed in D).

---

## File Structure

- `backend/framewise/config.py` (modify) — add `ml_remote_uri` + `ml_remote_token` Settings fields (env `FRAMEWISE_ML_REMOTE_URI`/`_TOKEN`).
- `backend/framewise/mlservice/__init__.py` (new) — package marker exporting `create_app`.
- `backend/framewise/mlservice/app.py` (new) — the FastAPI service: bearer dep + 3 endpoints. One responsibility: serve inference over HTTP.
- `backend/framewise/faces/inference.py` (modify) — add `RemoteUnavailable` + `RemoteBackend`.
- `backend/tests/test_mlservice.py` (new) — endpoint/auth tests (model monkeypatched for shape; one real-model process-frames test).
- `backend/tests/test_remote_backend.py` (new) — `RemoteBackend` mapping + `RemoteUnavailable` via `httpx.MockTransport` (no server/model).
- `backend/tests/test_inference_parity.py` (new) — Local vs Remote parity via ASGI (real model + fixtures).

**Conventions:** tests run from `backend/` with the venv active; pytest 9.x — **exit code is authoritative** (`rc=0`). Commits plain. The mlservice is a SEPARATE minimal app (no `HostOriginGuard`), so `TestClient(create_app())` with default base_url works.

---

## Task 1: Settings env fields

**Files:** Modify `backend/framewise/config.py`; Test `backend/tests/test_config_ml.py` (new)

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_config_ml.py`:
```python
from framewise.config import Settings


def test_ml_remote_env_fields(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_URI", "http://gpu.local:8001")
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", "secret123")
    s = Settings()
    assert s.ml_remote_uri == "http://gpu.local:8001"
    assert s.ml_remote_token == "secret123"


def test_ml_remote_defaults_empty():
    s = Settings(_env_file=None)
    assert s.ml_remote_uri == ""
    assert s.ml_remote_token == ""
```

- [ ] **Step 2: Run → FAIL**

Run: `cd backend && pytest -q tests/test_config_ml.py`
Expected: FAIL (`AttributeError`/validation — fields don't exist).

- [ ] **Step 3: Add the fields**

In `backend/framewise/config.py`, inside `class Settings`, after the `allowed_origins` line, add:
```python
    ml_remote_uri: str = Field(default="", validation_alias="FRAMEWISE_ML_REMOTE_URI")
    ml_remote_token: str = Field(default="", validation_alias="FRAMEWISE_ML_REMOTE_TOKEN")
```

- [ ] **Step 4: Run → PASS**

Run: `cd backend && pytest -q tests/test_config_ml.py`
Expected: PASS (2).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/config.py backend/tests/test_config_ml.py
git commit -m "feat(config): FRAMEWISE_ML_REMOTE_URI/TOKEN settings (Phase B)"
```

---

## Task 2: The ML service (`framewise.mlservice`)

**Files:** Create `backend/framewise/mlservice/__init__.py`, `backend/framewise/mlservice/app.py`; Test `backend/tests/test_mlservice.py`

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_mlservice.py`:
```python
import base64

import numpy as np
from fastapi.testclient import TestClient

import framewise.faces.pipeline as P
from framewise.contracts.embeddings import unpack_embedding
from framewise.mlservice import create_app

TOKEN = "test-token"


def _client(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", TOKEN)
    return TestClient(create_app(), raise_server_exceptions=False)


def test_healthz_open(monkeypatch):
    c = _client(monkeypatch)
    r = c.get("/healthz")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_hardware_requires_token(monkeypatch):
    c = _client(monkeypatch)
    assert c.get("/v1/hardware").status_code == 401
    r = c.get("/v1/hardware", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200 and "active" in r.json()


def test_process_frames_shape_and_auth(monkeypatch):
    # Monkeypatch the pipeline so no model loads; verify request handling + JSON shape.
    from framewise.contracts.enums import QualityFlag
    from framewise.faces.pipeline import FaceResult

    def fake_process_frames(images):
        out = []
        for i, _ in enumerate(images):
            out.append([FaceResult(
                bbox=np.array([1, 2, 3, 4], np.float32),
                det_score=0.9,
                landmarks=np.zeros((5, 2), np.float32),
                aligned=np.zeros((112, 112, 3), np.uint8),
                embedding=(np.arange(512, dtype=np.float32) / 100.0),
                flags=QualityFlag(0),
            )] if i == 0 else [])  # face only in the first frame
        return out

    monkeypatch.setattr(P, "process_frames", fake_process_frames)
    c = _client(monkeypatch)
    files = [("frames", (f"{i}.jpg", b"\xff\xd8fakejpeg", "image/jpeg")) for i in range(2)]

    assert c.post("/v1/process-frames", files=files).status_code == 401  # no token

    r = c.post("/v1/process-frames", files=files,
               headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 2
    assert data[0]["frame_index"] == 0 and len(data[0]["faces"]) == 1
    assert data[1]["faces"] == []
    face = data[0]["faces"][0]
    assert face["bbox"] == [1.0, 2.0, 3.0, 4.0]
    emb = unpack_embedding(base64.b64decode(face["embedding"]))
    assert emb.shape == (512,) and np.allclose(emb, np.arange(512) / 100.0, atol=1e-6)
    assert base64.b64decode(face["aligned_crop"])  # non-empty JPEG bytes
```
(Note: the service decodes the uploaded bytes only to hand them to `process_frames`, which is monkeypatched here — so the fake JPEG bytes are never actually decoded in this test. The service must therefore pass raw decoded arrays to `process_frames`; with the monkeypatch, decode results are unused. To keep decode from failing on the fake bytes, the service decodes with `cv2.imdecode` which returns `None` for invalid data — pass whatever it returns to the patched `process_frames`, which ignores it. This is fine for the shape test; the real-model path is covered by the parity test in Task 4.)

- [ ] **Step 2: Run → FAIL**

Run: `cd backend && pytest -q tests/test_mlservice.py`
Expected: FAIL (`ModuleNotFoundError: framewise.mlservice`).

- [ ] **Step 3: Create the package + app**

Create `backend/framewise/mlservice/__init__.py`:
```python
from framewise.mlservice.app import create_app

__all__ = ["create_app"]
```

Create `backend/framewise/mlservice/app.py`:
```python
"""Stateless remote ML service: wraps the local face pipeline behind HTTP so a
GPU box can serve inference for a low-spec orchestrator. No DB, no media, no
DATA_DIR — only model weights. Bearer-guarded /v1/*; open /healthz."""
import base64

import cv2
import numpy as np
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile

from framewise.config import get_settings
from framewise.contracts.embeddings import pack_embedding

_MODEL_READY = False


def require_token(authorization: str = Header(default="")) -> None:
    token = get_settings().ml_remote_token
    if not token or authorization != f"Bearer {token}":
        raise HTTPException(status_code=401, detail="missing or invalid token")


def _face_json(r) -> dict:
    ok, buf = cv2.imencode(".jpg", r.aligned)
    crop_b64 = base64.b64encode(buf.tobytes()).decode() if ok else ""
    return {
        "bbox": [float(x) for x in r.bbox],
        "det_score": float(r.det_score),
        "landmarks": [[float(x) for x in pt] for pt in r.landmarks],
        "flags": int(r.flags),
        "embedding": base64.b64encode(pack_embedding(r.embedding)).decode(),
        "aligned_crop": crop_b64,
    }


def create_app() -> FastAPI:
    app = FastAPI(title="Framewise ML Service", version="0.0.0")

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True, "model_loaded": _MODEL_READY}

    @app.get("/v1/hardware", dependencies=[Depends(require_token)])
    def hardware() -> dict:
        from framewise.faces.model import provider_info
        return provider_info()

    @app.post("/v1/process-frames", dependencies=[Depends(require_token)])
    async def process_frames_ep(frames: list[UploadFile] = File(...)) -> list:
        global _MODEL_READY
        from framewise.faces.pipeline import process_frames
        images = []
        for f in frames:
            data = await f.read()
            images.append(cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR))
        results = process_frames(images)
        _MODEL_READY = True
        return [{"frame_index": i, "faces": [_face_json(r) for r in faces]}
                for i, faces in enumerate(results)]

    return app
```

- [ ] **Step 4: Run → PASS**

Run: `cd backend && pytest -q tests/test_mlservice.py`
Expected: PASS (3 tests; no model loaded — `process_frames` is monkeypatched in the shape test).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/mlservice/ backend/tests/test_mlservice.py
git commit -m "feat(mlservice): stateless ML service (process-frames, hardware, healthz)"
```

---

## Task 3: `RemoteBackend` + `RemoteUnavailable`

**Files:** Modify `backend/framewise/faces/inference.py`; Test `backend/tests/test_remote_backend.py`

- [ ] **Step 1: Write the failing tests** (use `httpx.MockTransport` — no server, no model)

Create `backend/tests/test_remote_backend.py`:
```python
import base64

import cv2
import httpx
import numpy as np
import pytest

from framewise.contracts.embeddings import pack_embedding
from framewise.faces.inference import RemoteBackend, RemoteUnavailable


def _canned_response(request):
    # One frame, one face — echo a known embedding/crop.
    emb = (np.arange(512, dtype=np.float32) / 100.0)
    ok, buf = cv2.imencode(".jpg", np.zeros((112, 112, 3), np.uint8))
    face = {"bbox": [1, 2, 3, 4], "det_score": 0.9,
            "landmarks": [[0, 0]] * 5, "flags": 0,
            "embedding": base64.b64encode(pack_embedding(emb)).decode(),
            "aligned_crop": base64.b64encode(buf.tobytes()).decode()}
    return httpx.Response(200, json=[{"frame_index": 0, "faces": [face]}])


def _backend(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler),
                          base_url="http://ml.test")
    return RemoteBackend("http://ml.test", "tok", client=client)


def test_maps_response_to_faceresults():
    rb = _backend(_canned_response)
    out = rb.process_frames([np.zeros((10, 10, 3), np.uint8)])
    assert len(out) == 1 and len(out[0]) == 1
    f = out[0][0]
    assert f.embedding.shape == (512,)
    assert abs(float(np.dot(f.embedding, f.embedding)) - float(np.sum((np.arange(512)/100.0)**2))) < 1e-3
    assert f.aligned.shape == (112, 112, 3)
    assert list(f.bbox) == [1.0, 2.0, 3.0, 4.0]


def test_empty_images_returns_empty():
    rb = _backend(_canned_response)
    assert rb.process_frames([]) == []


def test_connect_error_is_remote_unavailable():
    def boom(request):
        raise httpx.ConnectError("refused", request=request)
    with pytest.raises(RemoteUnavailable):
        _backend(boom).process_frames([np.zeros((10, 10, 3), np.uint8)])


def test_5xx_is_remote_unavailable():
    def err(request):
        return httpx.Response(503, text="down")
    with pytest.raises(RemoteUnavailable):
        _backend(err).process_frames([np.zeros((10, 10, 3), np.uint8)])


def test_4xx_propagates_as_real_error():
    def bad(request):
        return httpx.Response(400, text="bad request")
    with pytest.raises(httpx.HTTPStatusError):
        _backend(bad).process_frames([np.zeros((10, 10, 3), np.uint8)])
```

- [ ] **Step 2: Run → FAIL**

Run: `cd backend && pytest -q tests/test_remote_backend.py`
Expected: FAIL (`ImportError: cannot import name 'RemoteBackend'`).

- [ ] **Step 3: Add `RemoteUnavailable` + `RemoteBackend` to `backend/framewise/faces/inference.py`**

Add these imports at the top of `inference.py` (keep the existing ones):
```python
import base64
```
Append to `inference.py` (after `LocalBackend`):
```python
class RemoteUnavailable(Exception):
    """Infra failure talking to the remote ML service (connect/timeout/5xx).
    Distinct from a genuine bad-response error so the worker can pause the queue
    instead of burning the job's retry budget."""


class RemoteBackend:
    """Talks to a remote `framewise.mlservice` over HTTP. JPEG-encodes frames,
    POSTs them as one multipart request, maps the response back to FaceResults.
    Raises RemoteUnavailable on infra failures; lets genuine 4xx errors propagate."""

    def __init__(self, base_url: str, token: str, timeout: float = 60.0,
                 client=None) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._client = client  # injected (tests / reuse); else one is made per call

    def process_frames(self, images: list[np.ndarray]) -> list[list[FaceResult]]:
        import cv2
        import httpx

        from framewise.contracts.embeddings import unpack_embedding
        from framewise.contracts.enums import QualityFlag

        if not images:
            return []
        files = []
        for i, img in enumerate(images):
            ok, buf = cv2.imencode(".jpg", img)
            files.append(("frames", (f"{i}.jpg", buf.tobytes(), "image/jpeg")))
        headers = {"Authorization": f"Bearer {self.token}"}
        owned = self._client is None
        client = self._client or httpx.Client(base_url=self.base_url, timeout=self.timeout)
        try:
            resp = client.post("/v1/process-frames", files=files, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code >= 500:
                raise RemoteUnavailable(f"remote {e.response.status_code}") from e
            raise
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout,
                httpx.TimeoutException, httpx.TransportError) as e:
            raise RemoteUnavailable(str(e)) from e
        finally:
            if owned:
                client.close()

        out: list[list[FaceResult]] = []
        for frame in data:
            faces = []
            for f in frame["faces"]:
                crop = cv2.imdecode(
                    np.frombuffer(base64.b64decode(f["aligned_crop"]), np.uint8),
                    cv2.IMREAD_COLOR)
                faces.append(FaceResult(
                    bbox=np.asarray(f["bbox"], np.float32),
                    det_score=float(f["det_score"]),
                    landmarks=np.asarray(f["landmarks"], np.float32),
                    aligned=crop,
                    embedding=unpack_embedding(base64.b64decode(f["embedding"])),
                    flags=QualityFlag(int(f["flags"])),
                ))
            out.append(faces)
        return out
```

- [ ] **Step 4: Run → PASS**

Run: `cd backend && pytest -q tests/test_remote_backend.py`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/inference.py backend/tests/test_remote_backend.py
git commit -m "feat(faces): RemoteBackend HTTP client + RemoteUnavailable (Phase B)"
```

---

## Task 4: Local↔Remote parity test (real model, in-process ASGI)

**Files:** Test `backend/tests/test_inference_parity.py`

- [ ] **Step 1: Write the test**

Create `backend/tests/test_inference_parity.py`:
```python
import cv2
import httpx
import numpy as np

from framewise.faces.inference import LocalBackend, RemoteBackend
from framewise.mlservice import create_app

TOKEN = "parity-token"


def test_local_remote_parity(face_image, monkeypatch):
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", TOKEN)
    img = cv2.imread(str(face_image("personA_1.jpg")))
    frames = [img, np.zeros_like(img)]   # one with a face, one blank

    local = LocalBackend().process_frames(frames)

    client = httpx.Client(transport=httpx.ASGITransport(app=create_app()),
                          base_url="http://ml.test")
    remote = RemoteBackend("http://ml.test", TOKEN, client=client).process_frames(frames)

    assert [len(f) for f in local] == [len(f) for f in remote]
    assert len(local[0]) >= 1 and remote[1] == []
    lf, rf = local[0][0], remote[0][0]
    # embeddings travel as exact float32 bytes -> identical (cosine == 1)
    assert float(np.dot(lf.embedding, rf.embedding)) > 0.9999
    assert np.allclose(lf.bbox, rf.bbox, atol=1e-3)
    assert int(lf.flags) == int(rf.flags)
    assert rf.aligned.shape == (112, 112, 3)
```

- [ ] **Step 2: Run → it should PASS immediately** (all the implementation already exists; this is the integration proof). 

Run: `cd backend && pytest -q tests/test_inference_parity.py`
Expected: PASS (1 test). Loads the real model once; Local and Remote share the same in-process `get_model()` singleton, so embeddings are byte-identical (cosine ≈ 1.0). If it fails, debug the serialization round-trip (embedding base64, crop JPEG, frame ordering) — do not weaken the assertions.

- [ ] **Step 3: Commit**

```bash
git add backend/tests/test_inference_parity.py
git commit -m "test(faces): Local vs Remote inference parity via in-process ASGI (Phase B)"
```

---

## Task 5: Full backend suite green

- [ ] **Step 1: Run the whole suite**

Run: `cd backend && python -m pytest tests/ -W ignore >/dev/null 2>&1; echo rc=$?`
Expected: `rc=0` (pytest 9.x; rc authoritative). New tests: config, mlservice, remote_backend, parity. Nothing else changed.

- [ ] **Step 2: Commit (only if anything needed touching)** — otherwise skip.
