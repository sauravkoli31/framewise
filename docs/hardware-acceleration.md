# Hardware Acceleration & Face Recognition Models

How Framewise runs its face model, what hardware it uses, and how to change either.

---

## 1. The face recognition model

Framewise uses **InsightFace `buffalo_l`** — a two-stage ONNX pipeline:

| Stage | Model | Output |
|---|---|---|
| **Detection** | RetinaFace-10GF (`det_10g.onnx`), 640×640 | bbox + 5-point landmarks |
| **Recognition** | **ArcFace** ResNet-50 @ WebFace600K (`w600k_r50.onnx`) | 512-d L2-normalized embedding |

> Note: `buffalo_l` **is** ArcFace — ArcFace is the recognition method it already uses. "Switching to ArcFace" is not a separate option; choosing a *different* model means a different pack/backbone (see §6).

Code: [`backend/framewise/faces/model.py`](../backend/framewise/faces/model.py). Embeddings: [`backend/framewise/contracts/embeddings.py`](../backend/framewise/contracts/embeddings.py) (`DIM = 512`).

---

## 2. Hardware acceleration (CPU / GPU)

**GPU support is a property of the ONNX Runtime *execution provider*, not the model.** The same `buffalo_l` runs on CPU, Apple GPU, or NVIDIA GPU depending only on which provider the installed runtime exposes.

`FaceModel` auto-selects the best available accelerator, preferring:

```
CUDAExecutionProvider  >  CoreMLExecutionProvider  >  CPUExecutionProvider
```

- **macOS (native):** the macOS `onnxruntime` wheel bundles **CoreML**, so the model runs on the **Apple GPU / Neural Engine**.
- **NVIDIA + `onnxruntime-gpu`:** runs on **CUDA**.
- **Linux/Docker (default image):** only CPU is present, so it runs on **CPU** — ORT silently drops unavailable providers and falls through, so the same code is safe everywhere.

### The `ctx_id` gotcha (why CPU was pinned before)
InsightFace's `prepare(ctx_id)` **force-resets every session to `CPUExecutionProvider` when `ctx_id < 0`** ([`arcface_onnx.py`/`scrfd.py`]). The old code used `ctx_id=-1`, which overrode any provider list → always CPU. Framewise now passes the provider list at construction **and** uses `ctx_id=0` whenever an accelerator leads, so the GPU provider survives. `ctx_id=-1` is used only in the CPU-only case (unchanged behaviour).

### Does switching hardware require re-embedding?
**No.** The same model on CPU vs Apple GPU vs CUDA produces numerically near-identical embeddings, so changing *hardware* is safe at any time — no re-embed, no re-cluster. (This differs from changing the *model* — see §6.)

---

## 3. The System / Hardware panel

**Settings → Hardware** shows, with a ~3 s live refresh:
- **In use:** the active accelerator (e.g. "Apple GPU / Neural Engine (CoreML)") with a GPU/CPU badge.
- **Available:** every execution provider the runtime exposes, flagged accelerator vs not, and which is active.
- **Live metrics** (only those obtainable without elevated privileges):
  - CPU utilization %, core count, load average, RAM used/total — via `psutil`.
  - **Apple GPU** utilization % + GPU memory — via `ioreg` (`IOAccelerator` `PerformanceStatistics`).
  - **NVIDIA GPU** utilization / memory / **temperature** — via `nvidia-smi`.

Backend: `GET /api/system/hardware` → [`backend/framewise/api/routers/system.py`](../backend/framewise/api/routers/system.py), [`backend/framewise/system/metrics.py`](../backend/framewise/system/metrics.py). Every field is best-effort: anything unreadable on the host is simply omitted; the endpoint never requires privileges and never fails on a missing metric.

### Temperature caveat
**Apple Silicon temperatures need root** (`powermetrics` reads the SMC). Framewise does **not** collect them, so on Mac the temperature is shown as unavailable. NVIDIA temps come free via `nvidia-smi`. (`metrics.temperature_available` tells the UI which case applies.)

---

## 4. Docker

| Target | Status | What's needed |
|---|---|---|
| **CPU** | ✅ works today | default image (`onnxruntime` on `python:3.12-slim`) |
| **NVIDIA CUDA** | needs a variant image | CUDA base (`nvidia/cuda:*-cudnn-runtime`) + `onnxruntime-gpu`; run with `--gpus all` / compose device reservations + host `nvidia-container-toolkit`. The in-container scan then reports CUDA. |
| **Apple GPU** | ❌ **not possible in Docker** | Docker Desktop on macOS runs a Linux VM with **no GPU passthrough**; CoreML only exists in macOS builds. Docker-on-Mac is CPU-only. To use the Apple GPU, run the app **natively** (as it runs locally now). |
| **AMD ROCm** | best-effort | Linux-only, fragile; deprioritized. |

Security note: the worker container is hardened (`cap_drop: ALL`, `read_only`, `no-new-privileges`). NVIDIA GPU access requires adding device mounts, which relaxes that posture — a conscious tradeoff.

---

## 5. Changing the accelerator

Today the accelerator is **auto-selected** (best available), which is why the local app uses CoreML with no configuration. A user-facing **hardware *selection*** (scan → pick → default GPU, with CPU fallback) is the natural next step:

- The scan/metrics/endpoint already exist (§3).
- Remaining work: an env/setting to override the auto-selection, propagated to the **worker** (the process that runs the model) — applies on worker restart. Rough effort: ~1 day native; +1 day for the NVIDIA Docker image. Apple-GPU "default" can only be honored when running natively (not in Docker).

---

## 6. Alternative models (if you want different accuracy/robustness)

All of these are GPU-capable (CUDA and/or Apple) because they run on ONNX Runtime, PyTorch, or TensorFlow:

| Model | Framework | Notes |
|---|---|---|
| `buffalo_l` (current) | ONNX | R50 ArcFace, balanced default |
| `antelopev2` | ONNX | **R100 ArcFace** — more accurate, heavier; drop-in pack swap |
| `buffalo_s` | ONNX | MobileFaceNet — faster/smaller |
| **AdaFace** | PyTorch → ONNX | best on **low-quality / video** frames; the strongest candidate if cross-video matching degrades |
| **TransFace** | PyTorch → ONNX | ViT, top IJB-C accuracy |

**Switching the *model* is not like switching hardware** — different models produce **incompatible embedding spaces**, so a swap requires **re-embedding all faces + re-clustering** (and ideally stamping an embedding-model/version so a mismatch is detected). Pick the model for accuracy/robustness; hardware is decided one layer down at the ONNX Runtime provider and is independent of the model choice. To keep a single acceleration story across models, export non-ONNX models (AdaFace/TransFace) to ONNX rather than adding a second runtime.

See also the cross-video clustering work (which fixed same-person-across-videos at the *policy* layer, not the model): [`docs/superpowers/specs/2026-06-07-cross-video-clustering-design.md`](superpowers/specs/2026-06-07-cross-video-clustering-design.md).

## Split deployment (remote GPU)

Framewise can offload the GPU-bound face inference (`DETECT_FACES`) to a separate
machine while the API, worker, PostgreSQL database, artifacts, and frontend stay on a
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
