# Remote ML — Phase F: Docker GPU Build + Deployment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Package the ML service for a GPU box — a `gpu` Dockerfile target (CUDA + onnxruntime-gpu + baked buffalo_l weights, stateless), a `docker-compose.ml.yml` to run it, and a split-deployment doc.

**Architecture:** A new `gpu` stage on a `nvidia/cuda:*-cudnn-runtime` base installs `framewise[ml]`, swaps CPU onnxruntime for `onnxruntime-gpu`, bakes the `buffalo_l` weights (download-only, no GPU needed at build), and runs `uvicorn framewise.mlservice:create_app --factory` with **no** alembic entrypoint (the service has no DB). `docker-compose.ml.yml` runs only that service with GPU reservations, a required `FRAMEWISE_ML_REMOTE_TOKEN`, port 8001, and no media/data volumes. The CPU `app` target (api/worker) is unchanged.

**Tech Stack:** Docker / BuildKit, NVIDIA CUDA runtime image, docker compose.

**Spec:** `docs/superpowers/specs/2026-06-14-remote-ml-processing-design.md` — "Docker & deployment".

**Environment caveat:** the CUDA GPU image is amd64-only and needs a GPU/large base, so it is **not built in this dev environment**. Verification here = compose-config validation + Dockerfile lint (`docker build --check`) + the ASGI entrypoint import + confirming the CPU `app` target still builds. The actual GPU build/run happens on the GPU box.

---

## File Structure

- `docker/Dockerfile` (modify) — append a `gpu` target after the `app` stage.
- `docker/docker-compose.ml.yml` (new) — runs the `ml-service` from the `gpu` target.
- `docs/hardware-acceleration.md` (modify) — add a "Split deployment (remote GPU)" section.

**Conventions:** Docker available locally (28.x). Commits plain. No app code changes — this phase is packaging + docs only.

---

## Task 1: `gpu` Dockerfile target + `docker-compose.ml.yml`

**Files:** Modify `docker/Dockerfile`; Create `docker/docker-compose.ml.yml`

- [ ] **Step 1: Append the `gpu` stage to `docker/Dockerfile`** (after the existing `app` stage, at end of file)

```dockerfile

# ---------------------------------------------------------------------------
# Stage: gpu — stateless remote ML service on a CUDA box (framewise.mlservice)
# Built/run only on an NVIDIA host; the CPU `app` target above is unaffected.
# ---------------------------------------------------------------------------
FROM nvidia/cuda:12.4.1-cudnn-runtime-ubuntu24.04 AS gpu

# Ubuntu 24.04 ships Python 3.12 (framewise requires >=3.12).
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        python3 python3-pip ffmpeg curl ca-certificates && \
    rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 10001 mluser && \
    useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin mluser

WORKDIR /app
COPY backend/ backend/
# Install framewise + ml deps, then swap CPU onnxruntime for the GPU build.
# (No torch: the production service serves buffalo_l via ONNX, not AdaFace.)
RUN python3 -m pip install --no-cache-dir --break-system-packages "./backend[ml]" && \
    python3 -m pip uninstall -y --break-system-packages onnxruntime && \
    python3 -m pip install --no-cache-dir --break-system-packages onnxruntime-gpu

ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    TMPDIR=/tmp \
    MPLCONFIGDIR=/tmp \
    HOME=/home/mluser

# Bake buffalo_l weights into the image (download only — no GPU needed at build).
RUN python3 -c "from insightface.utils import storage; storage.ensure_available('models', 'buffalo_l', root='/home/mluser/.insightface')" && \
    chown -R mluser:mluser /home/mluser/.insightface

WORKDIR /app/backend
USER mluser
EXPOSE 8001
# Stateless: NO alembic entrypoint (unlike the app image) — just serve.
CMD ["python3", "-m", "uvicorn", "framewise.mlservice:create_app", \
     "--factory", "--host", "0.0.0.0", "--port", "8001"]
```

- [ ] **Step 2: Create `docker/docker-compose.ml.yml`**

```yaml
# Remote ML service — run ONLY on the GPU box. The api/worker run elsewhere
# (docker/docker-compose.yml) and point FRAMEWISE_ML_REMOTE_URI at this host.
services:
  ml-service:
    image: framewise-ml:latest
    build:
      context: ..
      dockerfile: docker/Dockerfile
      target: gpu
    ports:
      - "8001:8001"
    environment:
      # Shared bearer secret — REQUIRED (compose errors if unset). Must match the
      # orchestrator's FRAMEWISE_ML_REMOTE_TOKEN.
      FRAMEWISE_ML_REMOTE_TOKEN: "${FRAMEWISE_ML_REMOTE_TOKEN:?set FRAMEWISE_ML_REMOTE_TOKEN}"
    # Stateless: no media/data volumes — model weights are baked into the image.
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: all
              capabilities: ["gpu"]
    security_opt:
      - "no-new-privileges:true"
    healthcheck:
      test:
        - CMD
        - python3
        - -c
        - |
          import urllib.request, sys
          try:
            urllib.request.urlopen("http://127.0.0.1:8001/healthz", timeout=5); sys.exit(0)
          except Exception:
            sys.exit(1)
      interval: 15s
      timeout: 5s
      retries: 5
      start_period: 30s
```

- [ ] **Step 3: Validate the new compose config + the Dockerfile syntax**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/.claude/worktrees/remote-ml
docker compose -f docker/docker-compose.ml.yml config >/dev/null && echo "ml compose: OK"
docker compose -f docker/docker-compose.yml config >/dev/null && echo "app compose: OK"
docker build --check -f docker/Dockerfile --target gpu . 2>&1 | tail -5; echo "(--check lints the gpu stage syntax without building)"
```
Expected: both compose configs print OK; `--check` reports no errors (warnings about the CUDA base needing amd64 are acceptable — the image is built on the GPU box, not here). If `docker build --check` isn't available, run `docker buildx build --check ...`; if neither, skip the lint and rely on the compose config + careful review.

- [ ] **Step 4: Confirm the CPU `app` target still builds** (the gpu stage must not break it)

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/.claude/worktrees/remote-ml
docker build -f docker/Dockerfile --target app -t framewise:phasef-check . >/dev/null 2>&1 && echo "app target builds: OK" || echo "app build FAILED — investigate"
```
Expected: `app target builds: OK` (multi-stage: targeting `app` never pulls the CUDA base). If it fails, the gpu stage introduced a syntax error earlier in the file — fix it.

- [ ] **Step 5: Confirm the ML service ASGI entrypoint imports** (the compose/Dockerfile `--factory` target)

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/.claude/worktrees/remote-ml/backend && . .venv/bin/activate && python -c "from framewise.mlservice import create_app; create_app(); print('factory target ok')"
```
Expected: `factory target ok`.

- [ ] **Step 6: Commit**

```bash
git add docker/Dockerfile docker/docker-compose.ml.yml
git commit -m "feat(docker): gpu target + docker-compose.ml.yml for the remote ML service (Phase F)"
```

---

## Task 2: Split-deployment docs

**Files:** Modify `docs/hardware-acceleration.md`

- [ ] **Step 1: Append a "Split deployment (remote GPU)" section** to `docs/hardware-acceleration.md`:

```markdown
## Split deployment (remote GPU)

Framewise can offload the GPU-bound face inference (`DETECT_FACES`) to a separate
machine while the API, worker, retired embedded database DB, artifacts, and frontend stay on a
low-spec host. Only the inference call is remote; everything else is unchanged.

### On the GPU box

Build and run just the ML service from the `gpu` image (CUDA + `onnxruntime-gpu`,
buffalo_l weights baked in, stateless — no DB or media):

    export FRAMEWISE_ML_REMOTE_TOKEN=<a-shared-secret>
    docker compose -f docker/docker-compose.ml.yml up --build -d

It listens on `:8001` with bearer-guarded `/v1/*` and an open `/healthz`. It needs
the NVIDIA Container Toolkit (the compose file reserves `driver: nvidia`).

### On the orchestrator (api + worker)

Run the normal stack (`docker/docker-compose.yml`). Point it at the GPU box —
either via env (bootstrap default) or the Settings → **ML Processing** panel:

    FRAMEWISE_ML_REMOTE_URI=http://<gpu-box>:8001
    FRAMEWISE_ML_REMOTE_TOKEN=<the-same-shared-secret>

In the UI: **Settings → ML Processing → Remote**, enter the URI + token, **Test
connection** (shows the remote GPU), then **Save**. The toggle takes effect within
one worker loop — no restart.

### Behavior when the remote is down

The worker watches the remote's `/healthz`. If it's unreachable, GPU work pauses:
`DETECT_FACES` jobs are not claimed (videos wait at `Detecting`), while everything
else (scan/probe/thumbnail/sample-frames/clustering, all local CPU) keeps flowing.
An in-flight job that hits the outage is released with no retry-budget cost and
resumes when the box returns. The Hardware panel shows `remote · unreachable`.

### Notes

- Run the **same Framewise version** on both hosts — the quality-gate logic travels
  with the code, so remote and local must agree.
- Use `https://` in the URI (and a TLS-terminating proxy on the GPU box) for
  over-internet deploys; bearer-over-plain-HTTP is fine on a trusted LAN.
- Embedding parity: frames travel as JPEG, so remote embeddings are functionally
  identical to local (cosine > 0.99) — well within the clustering thresholds.
```

- [ ] **Step 2: Commit**

```bash
git add docs/hardware-acceleration.md
git commit -m "docs: split deployment (remote GPU) guide (Phase F)"
```

---

## Task 3: Sanity — nothing else regressed

- [ ] **Step 1:** Quick confirm the app code is untouched (this phase is packaging/docs only): `cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/.claude/worktrees/remote-ml && git diff --name-only master..HEAD | grep -vE "^(docker/|docs/)" || echo "(only docker/ + docs/ changed — good)"`
   Expected: prints only the Phase F plan doc under `docs/` (and the earlier-committed plan); no `backend/` or `frontend/` source changes in this phase.
- [ ] **Step 2:** (Optional, heavy) full CPU smoke if desired: `make docker-smoke` from the repo root — builds + runs the CPU `app` image and hits `/api/health`. Not required for merge (Task 1 already confirmed the app target builds); run if you want the end-to-end CPU smoke.
