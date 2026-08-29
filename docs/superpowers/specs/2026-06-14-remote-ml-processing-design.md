# Remote ML Processing — Design

**Date:** 2026-06-14
**Status:** Approved for planning
**Amended:** 2026-06-15 — the embedding step is now **tensor-batched** (see
`2026-06-15-batched-face-embedding-design.md`). The "GPU batch-inference out of scope"
deferral below is superseded for embedding; sections updated inline are marked *(amended 2026-06-15)*.
**Topic:** Run GPU face inference on a separate machine while the backend + frontend run on a low-spec host.

## Goal

Let an operator run Framewise's ML processing either on the same host (today's
behavior) or on a separate, higher-spec GPU machine. The application backend
(API), the job worker, the retired embedded database DB, the artifact store, and the frontend run
on a low-spec host; only the GPU-bound face inference is offloaded to a remote
Docker service the backend talks to over HTTP.

The operator picks local vs. remote at runtime from the Settings page; an env
var supplies the bootstrap default for headless/Docker deploys.

## Why this shape

The processing pipeline is `SCAN → PROBE → THUMBNAIL → SAMPLE_FRAMES →
DETECT_FACES → RECLUSTER`. Of these, **only `DETECT_FACES` is GPU-bound**
(InsightFace `buffalo_l`: RetinaFace detect + ArcFace embed). ffmpeg frame
extraction, retired embedded database, online assignment, and clustering are CPU-light and stay
local. The natural offload boundary is therefore the **face-inference call**,
not the whole worker.

This avoids re-architecting the data layer. The whole system today shares a
local retired embedded database DB (WAL) and a content-addressed artifact store on one filesystem;
moving the *worker* remote would force retired embedded database → Postgres and the artifact store
→ shared/object storage. Offloading only inference keeps the DB, storage,
ffmpeg, and clustering exactly where they are.

### Reliability: no message broker

We deliberately **do not** introduce Kafka/MQTT or any broker. The existing
`jobs` table (`backend/framewise/jobs/queue.py`) is already a durable,
transactional work queue providing every property a broker would: persistence
(survives crash/restart), at-least-once delivery (`attempts`/`max_attempts` +
`claim_next`), visibility timeout (`lease_until` + `reclaim_orphans`), and
crash recovery (startup reclaim). The fault-tolerance unit is the **job**, not
the frame: `DETECT_FACES` is idempotent (it deletes the video's faces first and
crops are content-addressed), so retrying a whole job is always safe. The
remote call is a stateless synchronous RPC behind this queue.

A broker would add a stateful service to run/secure on the low-spec host to
decouple two processes that already share a database — net negative. The future
scaling path, if ever needed, is multiple `worker` processes against the same
queue (retired embedded database → Postgres if required), not a broker.

## Architecture

### The inference seam

Introduce an `InferenceBackend` abstraction consumed by the face pipeline:

```
InferenceBackend.process_frames(images: list[ndarray]) -> list[list[FaceResult]]
```

- **`LocalBackend`** — wraps the local pipeline's batched
  `process_frames(images)` *(amended 2026-06-15: no longer a per-image
  `[process_frame(img) for img]` loop — it detect/aligns the chunk and embeds all
  crops in one tensor-batch)* using the local `FaceModel` singleton
  (`faces/model.py`). Lazily constructed, so a remote-only deploy never imports
  insightface/onnxruntime.
- **`RemoteBackend`** — an HTTP client that batches `images` and POSTs them to
  the remote ML service, mapping the response back to `FaceResult`.

`faces/pipeline.py` keeps `process_frame(img)` (used by tests and the local
path); the worker's `detect_faces` handler drives the **batch** method so the
remote path can amortize HTTP overhead. `FaceResult` is unchanged
(`bbox, det_score, landmarks, aligned, embedding, flags`).

The worker resolves which backend to use **per `DETECT_FACES` job** by reading
current config from the DB, so the runtime toggle takes effect with no restart
and no model hot-swap.

### Batched, chunked frame streaming

The `detect_faces` handler processes a video's ~30–50 detection frames in
**chunks of `batch_size`** (configurable, default 16):

1. Read a chunk of detection-frame JPEGs from the **local** `DATA_DIR`.
2. `faces = backend.process_frames(chunk_images)`.
3. Store the returned faces (crops + `Face` rows) for that chunk.
4. Next chunk.

This bounds memory identically for local and remote. For `LocalBackend` it is
equivalent to today's per-frame loop, just grouped. For `RemoteBackend` each
chunk is **one HTTP request** (~50 frames → a few calls instead of 50).

> Note *(amended 2026-06-15)*: batching now helps **twice**. (1) Network: each
> chunk is one HTTP request. (2) GPU: inside `process_frames`, detection/alignment
> run per-frame but **all aligned crops in the chunk are embedded in a single
> tensor-batched `embed_batch` call** (the recognition ONNX is loaded with a
> dynamic batch dim — see the GPU build note). Detection (RetinaFace) is still
> per-frame; only the ArcFace embed is tensor-batched. (Original note: embedding
> was serial and true batch inference was deferred — superseded by
> `2026-06-15-batched-face-embedding-design.md`.)

### The remote ML service (`framewise.mlservice`)

A small FastAPI app (`create_app()` factory) that wraps the **existing**
`process_frame` + `provider_info`. It runs from the **same Docker image** as the
api/worker (built for GPU — see Docker), just a different command. Endpoints:

| Endpoint | Auth | Purpose |
|---|---|---|
| `POST /v1/process-frames` | bearer | Body = batch of frame JPEGs (multipart, one part per frame). Returns JSON aligned to input order: `[{frame_index, faces: [{bbox, det_score, landmarks, flags, embedding, aligned_crop}]}]`. `embedding` = base64 of packed float32[512] (reuses `pack_embedding`); `aligned_crop` = base64 JPEG. |
| `GET /v1/hardware` | bearer | The remote's `provider_info()` for the UI hardware panel. |
| `GET /healthz` | open | Liveness + model-loaded readiness, used by the worker's pause-watch and the preflight test. |

A bearer-token dependency guards `/v1/*`, comparing `Authorization: Bearer ...`
to `FRAMEWISE_ML_REMOTE_TOKEN`. The service is stateless: no DB, no media, no
`DATA_DIR` — only the model weights.

Because the remote runs the identical `process_frame`, remote and local produce
equivalent faces. **Constraint:** the remote and the orchestrator should run the
**same Framewise version**, since the quality-gate logic travels with the code.

## Configuration

The API and worker are **separate processes**, so runtime config lives in the
**DB** (not process memory or env alone) so both see one source of truth that
survives restart.

- **New table** `app_config(key TEXT PRIMARY KEY, value TEXT, updated_at)` — a
  small key-value store (one Alembic migration).
  Keys: `ml.mode` (`local`|`remote`), `ml.remote_uri`, `ml.remote_token`,
  `ml.timeout_seconds`, `ml.batch_size`.
- **Resolution order:** DB value → env default → built-in default. The env vars
  `FRAMEWISE_ML_REMOTE_URI` and `FRAMEWISE_ML_REMOTE_TOKEN` (added to
  `config.py` `Settings`) are the **bootstrap/headless default**; the UI
  override wins when a DB row is present. One helper
  `resolve_ml_config(session) -> MlConfig` (frozen dataclass) is the single read
  point for both processes.
- **Token handling:** a shared secret sent verbatim — it cannot be hashed like
  `password_hash`. Stored as-is in the DB (consistent with local-first,
  single-user) and **redacted** in all API responses (`token_set: true`, never
  the value).
- **Propagation:** the worker calls `resolve_ml_config` at the top of each loop
  iteration (a trivial retired embedded database read). Toggling in the UI writes the rows; the
  worker picks them up within one loop (~0.5s). No restart.

### Auth & transport (trust model)

Bearer token + TLS-ready: the remote requires the shared secret on every
`/v1/*` request and rejects requests without it. Works over plain HTTP on a
trusted LAN and over HTTPS when the configured URI is `https://`. One mechanism
covers home-LAN and over-internet deploys.

## Failure handling: pause-the-queue + `RemoteUnavailable`

When the remote is configured but a call fails, we **pause GPU work** rather
than burn the job's retry budget.

### Health watch

The worker keeps in-memory `RemoteHealth { healthy, last_checked, last_error }`,
refreshed by pinging the remote `GET /healthz` (with token, short timeout) on a
TTL: **~30s while healthy, ~5s while unhealthy** so recovery is detected
quickly.

### Claim-time gate

Add an optional `exclude_types: set[JobType]` param to `claim_next` →
`AND type NOT IN (:excluded)`:

- **Remote + healthy** → claim normally.
- **Remote + unhealthy** → claim with `exclude_types={DETECT_FACES}`. Everything
  else keeps flowing: `SCAN`, `PROBE`, `THUMBNAIL`, `SAMPLE_FRAMES`, and
  `RECLUSTER` (clustering is local CPU). Videos queue at the `DETECTING` stage
  until the GPU box returns; the rest of the library stays responsive.
- **Local mode** → no gating; runs `LocalBackend` exactly as today.

### `RemoteUnavailable` — no wasted retries

`RemoteBackend` raises a distinct **`RemoteUnavailable`** for infra failures
(connect error, timeout, 5xx, health-check fail), separate from a genuine
bad-response error. The worker handles them differently:

| Failure | Behavior |
|---|---|
| `RemoteUnavailable` (infra) | **release the job no-penalty** + flip remote → unhealthy; video stays `DETECTING` |
| Any other exception | unchanged: fail → retry → terminal fail + video `FAILED` |

Two surgical changes implement this:

1. **`q.release(conn, job_id)`** — sets the job back to `queued` and
   **decrements `attempts`** (undoing the claim-time bump), so an outage costs
   zero retry budget.
2. **`_video_txn` guard** (`media/handlers.py`) — skips the `FAILED` status
   stamp when the raised exception is `RemoteUnavailable` (it's the network's
   fault, not the video's), leaving the video in `DETECTING` to resume cleanly.
   `detect_faces` already rolls back its transaction on error and is idempotent,
   so the retry restarts clean.

Synergy: an outage flips health → the next loop skips `DETECT_FACES` → the
released job waits → when `/healthz` recovers it is claimed and finishes. No
retries consumed, no spurious failures.

## API surface

New router `api/routers/ml_config.py` (mounted under `/api`, covered by the
existing `HostOriginGuard` + password auth like other mutating routes):

- `GET /api/ml-config` → `{mode, remote_uri, token_set, timeout, batch_size, source}` (token redacted).
- `PUT /api/ml-config` → writes `app_config` rows.
- `POST /api/ml-config/test` → preflight `/healthz` + `/v1/hardware` against the
  supplied/current creds; returns `{ok, hardware, error}` so the UI can validate
  before saving.

`/system/hardware` (`api/routers/system.py`) grows `mode` and `health`:

- **Local** → today's local `provider_info()` + metrics, unchanged.
- **Remote + healthy** → accelerator info proxied from the remote
  `GET /v1/hardware` (briefly cached) → the panel shows the remote GPU.
- **Remote + unreachable** → last-known accelerator (if any) + `health:
  unreachable`.

## Frontend (Settings)

A new **"ML Processing"** panel in `app/Settings.tsx`, following the existing
`Panel` + shadcn `Input`/`Button` + `sonner` patterns, beside the Hardware
panel:

- **Mode toggle** — Local / Remote.
- **Remote URI** + **token** inputs (token is a password field, shows a "set"
  indicator, never echoes the stored value).
- **Test connection** → `POST /api/ml-config/test`; on success shows the remote
  GPU label, on failure the error — caught before saving.
- **Save** → `PUT /api/ml-config`.
- **Live status line** — reuses pollable `/system/hardware`: "ML running
  remotely at `host` — NVIDIA GPU (CUDA) · healthy" / "· unreachable".

New pieces: `hooks/queries/mlConfig.ts` (query + mutation + test), MSW handlers
in `mocks/handlers.ts`, RTL tests. The existing `hooks/queries/hardware.ts` /
`HardwareStatus` are extended to render `mode` + `health`.

## Docker & deployment

- **GPU build target** — the current image ships CPU `onnxruntime`. Add a `gpu`
  Dockerfile target on a CUDA runtime base (e.g. `nvidia/cuda:*-cudnn-runtime`)
  that installs `onnxruntime-gpu` (replacing CPU `onnxruntime`) plus ffmpeg and
  the `framewise` package, and **bakes the `buffalo_l` weights** at build time
  (the runtime is offline: `HF_HUB_OFFLINE=1`). The CPU `app` target remains the
  default for api/worker.
  - *(amended 2026-06-15)* **Required for batched embed on CUDA:** the recognition
    ONNX is loaded with its output batch dim patched to dynamic (handled in
    `FaceModel`). Stock buffalo_l declares a fixed `{1,512}` output; CPU/CoreML
    tolerate a batched `{N,512}` output with a warning, but the **CUDA EP
    hard-crashes** on it (verified on an RTX 4080). No extra Docker step — it's in
    the model-load code — but the GPU image is the path that depends on it.
- **`docker/docker-compose.ml.yml`** — runs only the `ml-service` on the GPU box
  from the GPU image, with GPU access (`gpus: all` / device reservations), the
  `FRAMEWISE_ML_REMOTE_TOKEN` env, an exposed port (e.g. 8001), and **no**
  media/data volumes (stateless).
- **Orchestrator compose** — `api` + `worker` on the low-spec host keep `/media`
  + `/data`; the worker no longer needs a GPU. `FRAMEWISE_ML_REMOTE_URI` /
  `FRAMEWISE_ML_REMOTE_TOKEN` env serve as the bootstrap default; the UI may
  override.
- Docs: a short section in `docs/hardware-acceleration.md` (or a new doc)
  describing the split deployment.

## Testing strategy (TDD)

1. **ml-service endpoints** — FastAPI TestClient + license-clean public-domain
   fixture frames: `/v1/process-frames` returns well-formed batched faces; auth
   rejects missing/bad token; `/healthz` / `/v1/hardware` shape.
2. **`RemoteBackend` client** — against the ml-service via httpx ASGI transport:
   maps batched responses → `list[list[FaceResult]]`; raises `RemoteUnavailable`
   on connect/timeout/5xx; chunks correctly at `batch_size`.
3. **★ Parity test** — same fixture frames through `LocalBackend` and
   `RemoteBackend` (in-process ml-service): equivalent results (bbox within tol,
   embedding cosine ≈ 1.0, identical flags). Proves remote ≡ local and guards
   against serialization drift.
4. **Config resolution** — DB overrides env; token redaction.
5. **Health-pause + `RemoteUnavailable`** — fake health: unhealthy → `claim_next`
   excludes `DETECT_FACES` while other jobs flow; `RemoteUnavailable` →
   `q.release` undoes the attempt and video stays `DETECTING` (not `FAILED`);
   healthy → resumes.
6. **`claim_next` exclude_types** — unit test.
7. **API** — ml-config GET/PUT/test + `/system/hardware` proxy (mocked remote).
8. **Frontend** — Settings ML panel (toggle, test success/error, status
   indicator) with RTL + MSW.

## Implementation sequencing

Each phase is independently testable and mergeable (matches the per-plan merge
cadence):

- **A. Inference seam** — `InferenceBackend` + `LocalBackend` as a pure refactor
  of the current local path; no behavior change. *(amended 2026-06-15: the
  `process_frames` batch method + tensor-batched `embed_batch` are delivered by
  `2026-06-15-batched-face-embedding-design.md`; Phase A reduces to wrapping that
  existing batched `process_frames` in the `InferenceBackend`/`LocalBackend`
  abstraction.)*
- **B. ML service + client** — `framewise.mlservice` app + `RemoteBackend` +
  the parity test.
- **C. Config** — `app_config` table + migration + `resolve_ml_config` +
  env additions + `ml_config` API + per-job backend selection in the worker.
- **D. Failure handling** — health watch + `claim_next` `exclude_types` +
  `q.release` + `RemoteUnavailable` + `_video_txn` guard.
- **E. UI + hardware** — `/system/hardware` proxy + Settings ML panel + hooks +
  mocks.
- **F. Docker** — GPU build target + `docker-compose.ml.yml` + docs.

## Out of scope / future

- True GPU batch-inference for **detection** (RetinaFace stays per-frame).
  *(amended 2026-06-15: tensor-batched **embedding** is now in scope and delivered by
  `2026-06-15-batched-face-embedding-design.md`.)*
- Multiple GPU workers / fleet fan-out (would revisit retired embedded database → Postgres).
- A broker (Kafka/MQTT) — explicitly rejected above.
- Auto-fallback to the local model on remote failure — rejected in favor of
  pause-the-queue.

## Key files touched

- `backend/framewise/faces/pipeline.py`, `faces/model.py` — inference seam.
- `backend/framewise/faces/inference.py` (new) — `InferenceBackend`,
  `LocalBackend`, `RemoteBackend`, `RemoteUnavailable`.
- `backend/framewise/mlservice/` (new) — remote FastAPI app.
- `backend/framewise/faces/handlers.py` — chunked batch processing in
  `detect_faces`.
- `backend/framewise/jobs/queue.py` — `claim_next(exclude_types=...)`,
  `release()`.
- `backend/framewise/worker/loop.py` — health watch + per-job backend selection.
- `backend/framewise/media/handlers.py` — `_video_txn` `RemoteUnavailable` guard.
- `backend/framewise/config.py` — env additions; `app_config` model + migration;
  `resolve_ml_config`.
- `backend/framewise/api/routers/ml_config.py` (new), `routers/system.py`.
- `frontend/src/app/Settings.tsx`, `hooks/queries/mlConfig.ts`,
  `components/HardwareStatus.tsx`, `mocks/handlers.ts`.
- `docker/Dockerfile`, `docker/docker-compose.ml.yml`, docs.
