# Framewise

A local-first, face-aware personal video library. It scans local and network
video folders, indexes metadata, generates thumbnails/previews, detects and
clusters faces, and lets you browse, filter, and play your collection from one
dark-mode web app — without uploading anything to the cloud.

## Services

| Service | What it is | Default address | Code |
| --- | --- | --- | --- |
| **Frontend** | React + Vite SPA. Built to static assets the backend serves; a Vite dev server is used while developing. | `:5173` (dev) / served by API (prod) | `frontend/` |
| **Backend API** | FastAPI app: REST + SSE, and serves the built SPA. | `:8000` | `framewise.api.app` |
| **Worker** | Runs the processing pipeline: probe → thumbnail → sample frames → detect faces → cluster. | — (no port) | `framewise.worker` |
| **ML service** *(optional)* | Stateless GPU inference. The worker offloads face detection/embedding to it instead of loading models itself. | `:8001` | `framewise.mlservice.app` |
| **Database** | SQLite by default; Postgres to run multiple workers. | `:5432` (Postgres) | — |

The API and worker share the same `framewise` package and the same configuration
file (`backend/.env`). The worker does the heavy lifting; the API is read/serve.

## Prerequisites

- **Python 3.12+** and [**uv**](https://docs.astral.sh/uv/) (manages the backend venv)
- **Node 20+** and **npm** (frontend)
- **ffmpeg** on `PATH` (probing, thumbnails, frame sampling)
- *Optional:* **Docker** (containerized run / Postgres), and an **NVIDIA GPU** for the ML service

## Configuration

Each service has a `.env.example`. Copy the ones you need and fill them in:

```sh
cp backend/.env.example  backend/.env     # API + worker (+ ML service); see file header
cp frontend/.env.example frontend/.env    # only if you add VITE_* vars (none required)
cp docker/.env.example   docker/.env      # only for the Docker workflow
```

> **Note on `backend/.env`:** "Settings" variables (paths, database URL, CORS,
> ML offload) are loaded from the file automatically. The "tuning" variables
> (`FRAMEWISE_WORKER_CONCURRENCY`, `FRAMEWISE_FFMPEG_HWACCEL`, …) are read from
> the *process environment* only. The launch commands below run
> `set -a && . ./.env && set +a` first, which exports everything so both kinds
> take effect.

## Run locally

### 1. Install dependencies

```sh
# Backend. Use `--extra ml` to run face inference on THIS machine; omit it if
# this box offloads inference to a remote ML service (see step 4).
cd backend && uv sync --extra ml

# Frontend
cd frontend && pnpm install
```

### 2. Database & migrations

SQLite (default) needs no server. To use Postgres instead, start one (or use
the bundled compose service) and set `FRAMEWISE_DATABASE_URL` in `backend/.env`:

```sh
docker compose -f docker/docker-compose.yml up -d db   # optional: Postgres on :5432
```

Then create/upgrade the schema (idempotent):

```sh
cd backend
set -a && . ./.env && set +a
uv run alembic upgrade head
```

### 3. Backend API + worker

Run each in its own terminal, from `backend/`:

```sh
# API  (http://127.0.0.1:8000 — check http://127.0.0.1:8000/api/health)
cd backend
set -a && . ./.env && set +a
uv run uvicorn framewise.api.app:create_app --factory --host 127.0.0.1 --port 8000
```

```sh
# Worker
cd backend
set -a && . ./.env && set +a
uv run python -m framewise.worker
```

### 4. ML service *(optional — run on the GPU box)*

Offloads inference so a low-spec orchestrator doesn't load models. On the GPU
box, set `FRAMEWISE_ML_REMOTE_TOKEN` in its `backend/.env`, then:

```sh
cd backend
uv sync --extra ml
set -a && . ./.env && set +a
uv run uvicorn framewise.mlservice.app:create_app --factory --host 0.0.0.0 --port 8001
```

On the **orchestrator** (the API/worker box), point it at the service and use the
same token in `backend/.env`:

```sh
FRAMEWISE_ML_REMOTE_URI=http://<gpu-box>:8001
FRAMEWISE_ML_REMOTE_TOKEN=<same-token-as-the-gpu-box>
```

### 5. Frontend

```sh
cd frontend
pnpm dev           # http://localhost:5173 — proxies /api to the backend on :8000
```

For a production-style run, build the bundle; the backend serves it at its own
origin (e.g. http://127.0.0.1:8000), no separate frontend process:

```sh
cd frontend && pnpm build      # outputs frontend/dist/
```

## Run with Docker

API + worker + Postgres together (migrations run automatically on start):

```sh
cp docker/.env.example docker/.env
# Set MEDIA_DIR, FRAMEWISE_ARTIFACTS_DIR, and FRAMEWISE_POSTGRES_DIR, then:
docker compose --env-file docker/.env -f docker/docker-compose.yml up --build
# API at http://127.0.0.1:8000
```

The artifact and database directories are configured independently. Either can
be on a different drive from the repository or the terminal's current
directory. For example, when running Docker Desktop on Windows, this stores
artifacts on `F:` and PostgreSQL on `G:` even if the command is launched from
`C:`:

```dotenv
MEDIA_DIR=F:/Videos
FRAMEWISE_ARTIFACTS_DIR=F:/Framewise/artifacts
FRAMEWISE_POSTGRES_DIR=G:/Framewise/postgres
```

The directories contain:

- `FRAMEWISE_ARTIFACTS_DIR` — thumbnails, preview and detection frames, face/hero crops,
  reference images, and generated hover previews.
- `FRAMEWISE_POSTGRES_DIR` — indexed video metadata, people, embeddings, jobs, settings,
  and watch history in PostgreSQL.

Use an absolute path for predictable deployments. Docker Desktop must be
allowed to access the selected drive. On Linux, the one-shot `storage-init`
service makes a newly created artifact directory writable by the non-root API
and worker containers.

Choose the location before the first start. Changing it later selects a new,
empty installation; it does not move an existing database or artifacts. Stop
Framewise and migrate or restore both directories together before starting
with a different location.

ML service on a GPU box (requires the NVIDIA container runtime):

```sh
export FRAMEWISE_ML_REMOTE_TOKEN=<shared-secret>   # or put it in docker/.env
docker compose --env-file docker/.env -f docker/docker-compose.ml.yml up --build   # :8001
```

## Tests

```sh
make test-backend     # pytest (backend)
make test-frontend    # vitest (frontend)
```

See the `Makefile` for more targets (e2e, golden path, benchmarks). Database
behavior and the dual SQLite/Postgres setup are covered in
[docs/postgres.md](docs/postgres.md); ffmpeg hardware decode in
[docs/hardware-acceleration.md](docs/hardware-acceleration.md); adding local
folders and SMB/NAS shares as sources in
[docs/sources.md](docs/sources.md).

## Trust model & privacy

Framewise is local-first: no analytics, no cloud sync, and the API image boots
under `--network none` by default. Nothing is sent off the machine unless you
opt in to the remote ML service.

### Reference-image feature

Uploading a reference photo of a person introduces **biometric data**:
Framewise stores the photo (re-encoded JPEG, content-addressed) and a 512-d
face embedding in the local data directory (`~/.framewise/data`). Neither
leaves the machine except in remote-ML mode, where they travel the same
JPEG-over-HTTP path already used for video frames (bearer-token guarded). In
that case the worker sends a re-encoded JPEG of the decoded image — the raw
upload bytes are never forwarded.

**Safe deployment requires loopback binding.** The API must be bound to
`127.0.0.1` (the default). The `HostOriginGuard` middleware blocks
DNS-rebinding attacks and cross-origin mutations, but it is *not*
authentication — there is no per-user login. Do not expose the API on a public
or shared network interface.

**Upload limits.** Only JPEG and PNG are accepted (magic-byte checked, not
content-type). Uploads are capped at 15 MB; the cap is enforced by streaming,
not buffering. The worker rejects images exceeding 50 MP or 8192 px on the
longest side as a decompression-bomb guard.

**Right to be forgotten.** A reference (its stored image, embedding, and DB
row) can be deleted via `DELETE /api/people/{id}/references/{ref_id}`. The
stored artifact is removed only when no other record references it. The same
control is surfaced in the Person detail view.

**No auto-tagging from reference embeddings.** Reference embeddings improve
face *suggestions* in the review queue; they are deliberately excluded from the
automatic assign and merge paths. A bad upload cannot silently mis-tag or merge
people — you always confirm.

**Migration note.** Before using the reference-image feature on an existing
install, run `alembic upgrade head` from `backend/`. This adds the
`person_references` table and `people.cover_crop_sha` column.
