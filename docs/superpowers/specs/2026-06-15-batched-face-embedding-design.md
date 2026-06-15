# Batched Face Embedding — Design

**Date:** 2026-06-15
**Status:** Approved (design)
**Topic:** Tensor-batch the ArcFace embedding step in `DETECT_FACES` instead of embedding one face at a time, and align the change with the inference seam in the remote-ML design.

## Problem / motivation

Today the face pipeline embeds **one aligned crop at a time**:
`faces/pipeline.py:process_frame` calls `model.embed(aligned)` per face, driven by
the `DETECT_FACES` job (`faces/handlers.py`) looping frame-by-frame, face-by-face.

A cross-machine benchmark (RTX 4080 SUPER / CUDA vs M2 Pro / CoreML, buffalo_l
ArcFace r50) showed batch=1 is **latency/overhead-bound, not compute-bound** — it
leaves the GPU mostly idle. Tensor-batching the embed is a large win for offline
bulk processing:

| batch | M2 Pro (CoreML) | RTX 4080 (CUDA) |
|---:|---:|---:|
| 1 | 258 emb/s | 468 emb/s |
| 64 | 517 emb/s (2.0×) | 1832 emb/s (3.9×) |

`DETECT_FACES` is an **offline bulk job**, not an interactive path (there is no
single-face interactive embed anywhere in the backend), so trading per-call
latency for throughput is appropriate.

## Decisions (validated with the user)

1. **Batch across frames**, not within a single frame (a frame has only 1–10 faces).
2. **Land on the remote-ML inference seam** (`process_frames(images) -> list[list[FaceResult]]`)
   rather than inventing a parallel batching path. This work implements the
   `process_frames` batch method + the **tensor-batching that the remote-ML spec
   deferred** as "out of scope".
3. **Keep `process_frame(img)`** as a backward-compatible wrapper (used by tests).
4. **Bake in the dynamic-output ONNX patch** so batched embed runs on CPU / CoreML /
   **CUDA** (the GPU build the remote service uses).
5. **Fold the edits to `docs/superpowers/specs/2026-06-14-remote-ml-processing-design.md`
   into this same plan.**
6. Default chunk size **16 frames** — a single module-level constant
   (`DETECT_BATCH_FRAMES = 16`), no new config axis. 16 frames × ~2–3 faces ≈ 30–50
   crops per embed call, the benchmark's sweet spot. Named to match the remote-ML
   spec's planned `ml.batch_size` so that project can later drive it from config; this
   plan introduces only the constant, not the `app_config` machinery.

## Architecture

A face is detect → align → embed. We split embedding off so it can be tensor-batched
across many aligned crops, while detection/alignment stay per-frame.

### Components

- **`FaceModel.embed_batch(crops: list[np.ndarray]) -> np.ndarray (N, 512)`**
  — one `ArcFaceONNX.get_feat(list)` call returning `(N, 512)`, then L2-normalize each
  row. `embed(x)` becomes `embed_batch([x])[0]` (single-face API preserved). Empty
  input returns `(0, 512)`.

- **Dynamic-output recognition session (in `FaceModel.__init__`).** buffalo_l's
  recognition ONNX declares a fixed `{1, 512}` output. CPU/CoreML tolerate a batched
  `{N, 512}` output with a warning; the **CUDA EP hard-crashes** (verified on the 4080).
  Fix: load the recognition model with its output batch dim patched to dynamic —
  `onnx.load(rec_file)` → set `graph.output[*].type.tensor_type.shape.dim[0]` to a
  `dim_param` (clearing `dim_value`) → `onnxruntime.InferenceSession(model.SerializeToString(), providers=...)`
  wrapped as the recognition model. The `.onnx` path comes from the existing
  `FaceAnalysis` app (located via a recursive glob of `~/.insightface/models/buffalo_l`).
  Detection uses the `FaceAnalysis` app loaded **detection-only**
  (`allowed_modules=["detection"]`) — otherwise `app.get()` would run ArcFace per
  face at batch=1 *inside* detection and defeat the batched embed. `onnx` is promoted
  from a transitive dep to a declared
  one in `backend/pyproject.toml`'s `ml` extra.

- **`pipeline.detect_and_align(img) -> list[DetectedFace]`** — detect → align →
  quality-gate, **no embedding**. `DetectedFace` = `bbox, det_score, landmarks,
  aligned, flags` (i.e. `FaceResult` minus `embedding`).

- **`pipeline.process_frames(images: list[np.ndarray]) -> list[list[FaceResult]]`**
  — the seam + the tensor-batch point:
  1. `detect_and_align` every image, keeping a per-image list of faces.
  2. Flatten all aligned crops across the chunk into one list, remembering each
     crop's `(image_index, det_index)`.
  3. One `embed_batch(all_crops)` call.
  4. Scatter embeddings back, building `FaceResult`s and regrouping per image
     (preserving per-frame order and `det_index`).
  Returns `[]`-per-image for images with no faces.

- **`pipeline.process_frame(img)` = `process_frames([img])[0]`** — kept verbatim in
  behavior for `test_faces_pipeline.py` / `test_faces_recluster_realdata.py`.

- **`detect_faces` job (`faces/handlers.py`)** — process the video's detection frames
  in **chunks of `DETECT_BATCH_FRAMES`** (16): read the chunk's JPEGs from `DATA_DIR`,
  `process_frames(chunk)`, then for each returned face encode+save the crop and insert
  the `Face` row. Next chunk. Memory is bounded by one chunk regardless of video length.

### Data flow (job)

```
DetectionFrame rows ──chunk(16)──▶ [imread] ──▶ process_frames(chunk)
                                                   │ detect_and_align ×16
                                                   │ embed_batch(all crops)  ◀── one GPU call
                                                   ▼
                              per-(frame,det_index) FaceResult ──▶ save crop + Face row
```

## Invariants preserved (behavior-preserving)

Only *when* embeddings are computed changes (batched, after align), not *what* is
stored. Unchanged: per-frame `det_index` ordering and the
`uq_faces_natural(video_id, frame_id, det_index)` constraint; idempotent re-run
(delete-faces-then-insert); content-addressed crop dedup; the
`assign_online` → enqueue `RECLUSTER` → video `CLUSTERING`→`READY` handoff;
`FaceResult` shape; quality-gate semantics. A batched run produces the **same**
`Face` rows (count, det_index, embeddings within fp tolerance) as today's per-face run.

## Relationship to the remote-ML design (folded into this plan)

This work implements part of the remote-ML spec's **Phase A** (the `process_frames`
batch method) and supersedes its "true batch inference is out of scope" deferral.
The following edits to `docs/superpowers/specs/2026-06-14-remote-ml-processing-design.md`
have **already been applied** (2026-06-15; see that file's *(amended 2026-06-15)*
markers) — listed here for traceability, not as pending plan tasks:

- **Lines 89–92 ("Note: batching amortizes HTTP not GPU … out of scope")** — replace:
  embedding is now **tensor-batched** inside `process_frames`, so the remote service
  benefits twice — HTTP chunking **and** a single batched GPU embed per chunk.
- **`LocalBackend.process_frames` (line 60)** — no longer `[process_frame(img) for img]`;
  it calls the new batched `process_frames`.
- **Out of scope (line 293)** — narrow "true GPU batch-inference" to **detection only**
  (RetinaFace stays per-frame); embedding batching is now delivered.
- **GPU build target (line ~235)** — add that the GPU image **must** use the
  dynamic-output recognition model; stock onnxruntime-gpu/CUDA crashes on the
  `{1,512}` output under batching.
- **Phase A bullet (line ~279)** — note `process_frames` + tensor-batched embed are
  delivered by the batched-embedding work; Phase A reduces to wrapping it in
  `InferenceBackend`/`LocalBackend`.

Scope boundary: this plan does **not** build `InferenceBackend`/`RemoteBackend`, the
`mlservice` app, config, or failure handling — those remain the remote-ML project.
It only makes the local pipeline batch-capable and updates that spec to match.

## Testing (TDD)

- `test_embed_batch` — N crops → `(N, 512)`, each row L2-normalized; `embed_batch([x])[0]`
  equals `embed(x)` within tolerance (parity); empty list → `(0, 512)`.
- `test_detect_and_align` — returns faces with aligned 112×112 crops and **no**
  embedding; count/det ordering matches `process_frame`.
- `test_process_frames_batches` — multi-image input returns `list[list[FaceResult]]`
  with correct per-image grouping; results equal per-image `process_frame` (batching is
  behavior-preserving); empty and no-face images handled.
- Existing `test_faces_pipeline.py` / `test_faces_recluster_realdata.py` must stay green
  (`process_frame` unchanged in behavior).
- Dynamic-output: on the local EP, `embed_batch` returns correct shape and matches
  per-image `embed` within tolerance (guards the ONNX patch).
- Job-level (existing detect-faces test): same `Face` rows produced with chunked
  batched processing.

## Out of scope

- Batching **detection** (RetinaFace stays per-frame — different model; the win is in
  recognition).
- FP16 / TensorRT (separate lever).
- Building the `InferenceBackend`/`RemoteBackend`/`mlservice`/config (remote-ML project).
- Any interactive single-face path (none embeds today).

## Key files touched

- `backend/framewise/faces/model.py` — `embed_batch`, dynamic-output recognition session.
- `backend/framewise/faces/pipeline.py` — `detect_and_align`, `process_frames`,
  `process_frame` wrapper, `DetectedFace`.
- `backend/framewise/faces/handlers.py` — chunked batched `detect_faces`.
- `backend/pyproject.toml` — declare `onnx` in the `ml` extra.
- `backend/tests/test_faces_pipeline.py` (+ new batch tests).
- `docs/superpowers/specs/2026-06-14-remote-ml-processing-design.md` — the edits above
  (already applied 2026-06-15; not a plan task).

## Success criteria

- `DETECT_FACES` computes embeddings in batches (one `embed_batch` per frame-chunk),
  producing the same `Face` rows as before.
- Batched embed runs on CPU, CoreML, and CUDA (no `{1,512}` crash).
- `make test-backend` green, including the new batch tests and unchanged `process_frame`
  behavior.
- The remote-ML spec reflects tensor-batched embedding.
