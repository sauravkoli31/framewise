# Remote ML — Phase A: Inference Seam Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Introduce an `InferenceBackend` seam with a `LocalBackend` that wraps the existing batched `pipeline.process_frames`, and route the `DETECT_FACES` job through it — a pure refactor with no behavior change.

**Architecture:** New `faces/inference.py` defines `InferenceBackend` (a `Protocol` with `process_frames(images) -> list[list[FaceResult]]`) and `LocalBackend`, which lazily delegates to `framewise.faces.pipeline.process_frames` (lazy import so a future remote-only deploy never imports insightface/onnxruntime on the API host). `detect_faces` constructs a `LocalBackend` once and calls it per chunk. Phase C later swaps the constructor for a config-resolved backend.

**Tech Stack:** Python, SQLAlchemy (job handler), pytest.

**Spec:** `docs/superpowers/specs/2026-06-14-remote-ml-processing-design.md` — "The inference seam" + Phase A. `RemoteBackend`/`RemoteUnavailable` are out of scope here (Phase B/D).

---

## File Structure

- `backend/framewise/faces/inference.py` (new) — `InferenceBackend` protocol + `LocalBackend`. One responsibility: the inference seam.
- `backend/framewise/faces/handlers.py` (modify) — `detect_faces` uses a `LocalBackend` instance through the seam instead of importing `pipeline.process_frames` directly.
- `backend/tests/test_faces_inference.py` (new) — seam unit test (delegation, no model load).

**Conventions:** backend tests run from `backend/` with the venv active (`pytest -q tests/<file>`). pytest is 9.x — its progress shows `.`/`u`(subtests) chars and may omit a "N passed" line; **the exit code is authoritative** (`rc=0` = green). Commits plain (no co-author footer).

---

## Task 1: `InferenceBackend` seam + `LocalBackend`

**Files:**
- Create: `backend/framewise/faces/inference.py`
- Test: `backend/tests/test_faces_inference.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_faces_inference.py`:
```python
import framewise.faces.pipeline as P
from framewise.faces.inference import InferenceBackend, LocalBackend


def test_local_backend_delegates_to_pipeline(monkeypatch):
    """LocalBackend.process_frames forwards to pipeline.process_frames and
    returns its result unchanged (no model load — pipeline is monkeypatched)."""
    calls = {}

    def fake_process_frames(images):
        calls["n"] = len(images)
        return [["FACE"] for _ in images]

    monkeypatch.setattr(P, "process_frames", fake_process_frames)
    out = LocalBackend().process_frames([object(), object(), object()])
    assert calls["n"] == 3
    assert out == [["FACE"], ["FACE"], ["FACE"]]


def test_local_backend_is_an_inference_backend():
    assert isinstance(LocalBackend(), InferenceBackend)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && pytest -q tests/test_faces_inference.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'framewise.faces.inference'`.

- [ ] **Step 3: Create `backend/framewise/faces/inference.py`**

```python
"""Inference seam: the face pipeline talks to an `InferenceBackend` so GPU work
can run locally (today) or, later, on a remote ML service. Phase A ships only
`LocalBackend`; `RemoteBackend` arrives in a later phase.

`LocalBackend` imports the pipeline (and therefore insightface/onnxruntime)
lazily inside `process_frames`, so importing this module — or running a
remote-only deploy that never calls the local backend — stays light."""
from typing import Protocol, runtime_checkable

import numpy as np

from framewise.faces.pipeline import FaceResult


@runtime_checkable
class InferenceBackend(Protocol):
    """Detect + embed faces for a batch of frames. Returns one list of
    FaceResult per input image, in input order."""

    def process_frames(self, images: list[np.ndarray]) -> list[list[FaceResult]]:
        ...


class LocalBackend:
    """Runs the local face pipeline in-process (today's behavior)."""

    def process_frames(self, images: list[np.ndarray]) -> list[list[FaceResult]]:
        from framewise.faces.pipeline import process_frames
        return process_frames(images)
```

Note: importing `FaceResult` at module top is fine — `faces/pipeline.py`'s top-level imports (`align`, `model`, `quality`) do pull insightface lazily only when functions run, but to keep this module importable without insightface, import `FaceResult` lazily too if the top-level import proves heavy. If `from framewise.faces.pipeline import FaceResult` at module top causes insightface to load at import time, move it into a `TYPE_CHECKING` block and drop the annotation's runtime dependency. (Verify in Step 4; pipeline.py imports `get_model` which is lazy, so a top-level import of `FaceResult` only triggers pipeline.py's module body, which imports `framewise.faces.model` — that module defers insightface to `FaceModel.__init__`. So top-level `FaceResult` import is light. Keep it as written.)

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && pytest -q tests/test_faces_inference.py`
Expected: PASS (2 tests). The delegation test never loads a model (pipeline.process_frames is monkeypatched).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/inference.py backend/tests/test_faces_inference.py
git commit -m "feat(faces): InferenceBackend seam + LocalBackend (Phase A)"
```

---

## Task 2: Route `DETECT_FACES` through the seam

**Files:**
- Modify: `backend/framewise/faces/handlers.py`
- Test: `backend/tests/test_faces_handlers.py` (existing e2e is the regression guard)

- [ ] **Step 1: Baseline — confirm the e2e guard passes now**

Run: `cd backend && pytest -q tests/test_faces_handlers.py`
Expected: PASS. If not, STOP and report BLOCKED.

- [ ] **Step 2: Swap the direct pipeline import for the seam**

In `backend/framewise/faces/handlers.py`, change the import line:
```python
from framewise.faces.pipeline import process_frames
```
to:
```python
from framewise.faces.inference import LocalBackend
```

- [ ] **Step 3: Use a backend instance in `detect_faces`**

In `detect_faces`, just after the `frames = list(...)` query and before the chunk loop, add:
```python
        backend = LocalBackend()
```
Then in the chunk loop, change the call from:
```python
            for fr, faces in zip(used, process_frames(images)):
```
to:
```python
            for fr, faces in zip(used, backend.process_frames(images)):
```
Everything else (chunking by `DETECT_BATCH_FRAMES`, `det_index`, crop save, `Face` insert, `assign_online`/`RECLUSTER` tail) stays exactly the same.

- [ ] **Step 4: Run the e2e regression + integration tests**

Run: `cd backend && pytest -q tests/test_faces_handlers.py tests/test_pipeline_integration.py`
Expected: PASS — identical `Face` rows as before; the job now embeds through `LocalBackend` (which delegates to the same `pipeline.process_frames`).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/handlers.py
git commit -m "refactor(faces): route DETECT_FACES through the InferenceBackend seam (Phase A)"
```

---

## Task 3: Full backend suite green

- [ ] **Step 1: Run the whole suite**

Run: `make test-backend` (or `cd backend && pytest tests/ -W ignore >/dev/null 2>&1; echo rc=$?`)
Expected: `rc=0` — all tests pass (pytest 9.x prints `.`/`u` progress; rc is authoritative). No behavior changed; the seam is a pass-through.

- [ ] **Step 2: Commit (only if anything needed touching)** — otherwise skip.
