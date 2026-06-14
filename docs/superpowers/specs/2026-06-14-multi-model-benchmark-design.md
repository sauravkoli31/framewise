# Multi-model × CPU/GPU face-recognition benchmark

**Date:** 2026-06-14
**Status:** Approved (design)

## Problem

Framewise ships one face model in production: InsightFace `buffalo_l` (RetinaFace
detector + ArcFace `w600k_r50` recognition), run on the best available ONNX Runtime
provider (CUDA > CoreML > CPU). The existing `benchmarks/run_pipeline.py` benchmarks
*that one model* across providers (CPU vs CoreML) and reports cross-provider embedding
parity.

We want to compare **multiple recognition models** — `buffalo_l`, `buffalo_s`,
`antelopev2`, and **AdaFace** (a non-InsightFace PyTorch model) — on **both CPU and GPU**,
measuring **both speed and recognition accuracy**, so we can make an informed model choice.

## Goals

- Compare recognition models on **speed** (latency, throughput, warmup, CPU↔GPU parity).
- Compare recognition models on **accuracy** (LFW verification + optional labeled-folder
  verification and clustering quality).
- A **pluggable adapter** interface so models (InsightFace packs and non-InsightFace
  models like AdaFace) can be added incrementally without redesign.
- Keep the existing `run_pipeline.py` provider-parity tool unchanged.

## Key decisions (validated with the user)

1. **Both speed and accuracy** are measured.
2. **Pluggable adapter** + InsightFace packs working end-to-end + a **real AdaFace adapter**
   (not a stub).
3. Accuracy via **LFW pairs (default)** + **optional user-supplied labeled folder**.
4. **Hold detection + alignment constant** (one fixed detector) so recognition models are
   compared on identical aligned crops — this is the headline framing.
5. **Cross-platform** — runs on macOS, Windows, and Linux with whatever accelerator is
   present. **"CPU vs GPU" resolves per-backend, per-machine, never hardcoded**:
   - InsightFace `gpu` → the highest-preference *available* ONNX EP, resolved by reusing
     production's `framewise.faces.model.select_providers` / `PROVIDER_PREFERENCE`
     (CUDA > TensorRT > ROCm > CoreML > CPU). `cpu` → CPU EP. So it picks NVIDIA on a CUDA
     box, AMD on ROCm, Apple GPU/ANE on a Mac — same selection production uses.
   - AdaFace `gpu` → torch `cuda` if available, else `mps` (Apple) if available, else the
     device is skipped with a note. `cpu` → torch cpu. AdaFace runs as **native torch**, not
     converted to ONNX.
   - A `gpu` request on a machine with no accelerator for that backend is **skipped + logged**
     (same graceful-skip pattern `run_pipeline.py` already uses), never silently run on CPU.
6. **`arcface`** aliases to `buffalo_l` (buffalo recognition *is* ArcFace) with a printed note.

### Environment grounding

- Accelerator and backend are **detected at runtime**, so a single invocation behaves
  correctly on any machine; results are tagged with the platform + device names (see §6) so
  JSON from different machines is self-describing and comparable.
- The packages that expose a GPU differ by platform and are the user's responsibility to
  install: `onnxruntime` (CPU + CoreML on macOS) vs `onnxruntime-gpu` (CUDA on Linux/Windows);
  and the matching torch wheel (cuda / cpu / mps). The benchmark uses whatever is installed
  and reports the actual backend — it does not install or assume a specific wheel.
- `torch` is an optional extra used only by AdaFace; InsightFace-only runs need no torch.

## Architecture

A face pipeline is detect → align → embed. InsightFace packs bundle a detector + recognition
net; AdaFace is recognition-only. To compare *recognition* fairly we fix detection+alignment
and vary only the embedder.

### 1. Module layout (new files under `benchmarks/`)

- **`model_adapters.py`** — the `Recognizer` abstraction + concrete adapters.
- **`run_models.py`** — the model × device matrix runner (speed + accuracy). Does **not**
  modify `run_pipeline.py`.
- **`lfw.py`** — LFW download + pairs-protocol loader (gitignored data dir).
- **`verification.py`** — verification metrics (ROC-AUC, acc@best-threshold, TAR@FAR).
  Clustering metrics continue to come from existing `metrics.py`.
- **`vendor/adaface/net.py`** — vendored AdaFace backbone (MIT, from `mk-minchul/AdaFace`).
  Checkpoints are **not** committed.

### 2. Adapter interface

```python
class Recognizer(Protocol):
    name: str            # "buffalo_l", "adaface_ir50", ...
    dim: int             # 512
    actual_backend: str  # e.g. "CoreMLExecutionProvider" or "mps" / "cpu"
    def embed(self, aligned_bgr_112: np.ndarray) -> np.ndarray: ...  # L2-normed float32[dim]
```

- **`InsightFaceRecognizer(pack, device)`** — wraps
  `FaceAnalysis(name=pack).models["recognition"]`, calls `get_feat`. Supports `buffalo_l`,
  `buffalo_s`, `buffalo_m`, `buffalo_sc`, `antelopev2`. `"arcface"` aliases to `buffalo_l`
  with a printed note. Device maps: `gpu` → `select_providers(available)` (the production
  ONNX-EP preference: CUDA > TensorRT > ROCm > CoreML > CPU, filtered to what's installed),
  `cpu` → `[CPUExecutionProvider]`. ctx_id rule mirrors `faces/model.py` (>= 0 to keep an
  accelerator, -1 only when CPU leads).
- **`AdaFaceRecognizer(arch, ckpt, device)`** — torch; lazy-imports torch with a helpful
  error if absent. The model token encodes the arch (`adaface_ir50` / `adaface_ir101`); the
  backbone is built from vendored `net.py` accordingly, weights from `--adaface-ckpt` (manual
  download; Google-Drive-hosted, cannot auto-fetch). Running more than one AdaFace variant in
  a single invocation is out of scope — invoke twice with different ckpts. Preprocessing
  pinned to AdaFace `inference.py`: BGR crop → `(x/255 - 0.5)/0.5` → NCHW float tensor; takes
  the `feature` output and L2-normalizes. Device maps: `gpu` → torch `cuda` if available else
  `mps` if available else **skip** (logged); `cpu` → torch `cpu`.

### 3. Shared detection + alignment (held constant)

One detector — buffalo_l's RetinaFace — runs once over the input. Per face:
`insightface.utils.face_align.norm_crop(img, kps)` → 112×112 BGR crop. Every recognizer
embeds these identical crops. Crop sources:

- **`--video PATH`** → reuse `run_pipeline.decode_frames` + detect → crops (production-like,
  primary speed source).
- **LFW / labeled-folder images** → detect the highest-scoring face per image.

### 4. Speed measurement (per model × device)

Embed the same crop batch. Report `warmup_s`, `per_embed_ms_mean`, `per_embed_ms_p95`,
`embeds_per_s`, and **CPU↔GPU embedding parity** (cosine of the same crop embedded on each
device — same idea as the existing cross-provider parity). Detection time is reported once
as a fixed preamble, not a per-model comparison axis (documented limitation).

### 5. Accuracy measurement

- **LFW (`--lfw`)**: download deepfunneled images + official `pairs.txt` (6000 pairs,
  10 folds) into gitignored `benchmarks/data/lfw/`. Detect+align both images of each pair,
  embed per model, cosine. Report standard **10-fold accuracy ± std**, **ROC-AUC**,
  **TAR@FAR=1e-3**, and best threshold. Pairs with no detectable face are skipped and counted.
- **Labeled folder (`--labeled-dir`)**: layout `person_X/*.jpg`. Detect+align highest-scoring
  face per image, embed per model. Then per model: (a) all-pairs verification (same metrics),
  and (b) **clustering quality** — feed embeddings to `framewise.faces.core.greedy_threshold_labels`
  then `metrics.evaluate` against the folder labels (ARI / precision / recall / F1). This ties
  directly into the production clustering thresholds.

### 6. Output + charts

`results/models.json`:

```json
{
  "machine": "platform.platform()", "onnxruntime": "...", "torch": "... or null",
  "ort_providers_available": ["CUDAExecutionProvider", "CPUExecutionProvider"],
  "gpu_name": "NVIDIA RTX 4090 / Apple M3 / null",
  "detector": {"pack": "buffalo_l", "detect_ms_mean": 0.0, "faces": 0},
  "speed":   {"<model>": {"<device>": {"warmup_s": 0, "per_embed_ms_mean": 0,
              "per_embed_ms_p95": 0, "embeds_per_s": 0, "actual_backend": "...",
              "parity_cpu_vs_gpu": {"cosine_mean": 0, "cosine_min": 0}}}},
  "accuracy": {"lfw": {"<model>": {"auc": 0, "accuracy": 0, "accuracy_std": 0,
               "tar_at_far_1e-3": 0, "threshold": 0, "skipped_pairs": 0}},
               "labeled_dir": {"<model>": {"verification": {...}, "clustering": {...}}}}
}
```

Extend `make_charts.py` with: embeds/s bars (model × device), accuracy bars, and a
**speed-vs-accuracy scatter** (the chart for picking a model).

### 7. CLI + Makefile

```
python run_models.py --models buffalo_l,buffalo_s,antelopev2,adaface_ir50 \
    --devices cpu,gpu [--video V.mov] [--lfw] [--labeled-dir DIR] \
    [--adaface-ckpt CKPT] [--out results/models.json]
```

At least one data source (`--video`, `--lfw`, or `--labeled-dir`) is required. Unavailable
devices are skipped (matching today's pattern). New `make bench-models` target with vars
`MODELS=`, `DEVICES=`, `VIDEO=`, `LFW=1`, `LABELED_DIR=`, `ADAFACE_CKPT=`.

### 8. Testing (CI-safe — no model downloads required)

- `tests/test_verification.py` — AUC / acc / TAR math on synthetic cosines with known answers.
- `tests/test_lfw.py` — `pairs.txt` parsing against a tiny inline fixture.
- `tests/test_model_adapters.py` — AdaFace preprocessing (tensor shape + values in [-1, 1])
  via a fake 2-layer net; interface contract (output L2-normed, dtype float32) via a stub
  recognizer. Real-model loads are opt-in and skipped when weights are absent.

## Dependencies & gotchas

- **torch** added as an *optional* extra in `benchmarks/requirements.txt`; InsightFace-only
  runs need no torch. The platform-appropriate wheel is the user's responsibility — CUDA build
  on a Linux/Windows NVIDIA box, default arm64 wheel (includes MPS) on Apple Silicon, CPU
  wheel elsewhere. README documents the per-platform install hints for both torch and
  `onnxruntime` vs `onnxruntime-gpu`.
- **AdaFace checkpoints** downloaded manually by the user (gitignored); not auto-fetched.
- **LFW** is real-person data — gitignored, never committed (consistent with the fixture
  policy in `fixtures/` and `benchmarks/datasets.py`); flagged as research-use in the README.
- **ctx_id gotcha** (from `faces/model.py`): insightface `prepare(ctx_id < 0)` force-resets
  every session to CPU; use `ctx_id >= 0` to keep an accelerator.

## Out of scope

- Per-pack **full-pipeline** detector speed (each InsightFace pack using its own bundled
  detector) — possible future `--full-pipeline` flag.
- Auto-downloading AdaFace weights.
- Committing any real face data (LFW images, custom folders, real embeddings).

## Success criteria

- `make bench-models MODELS=buffalo_l,buffalo_s DEVICES=cpu,gpu VIDEO=...` produces a
  `results/models.json` with per-model × per-device speed and CPU↔GPU parity.
- Adding `--lfw` produces per-model LFW accuracy / AUC / TAR@FAR.
- An AdaFace model with a supplied checkpoint runs on cpu and the local GPU (mps or cuda)
  and appears in the same tables.
- The same command runs unmodified on macOS (CoreML), a Linux/Windows CUDA box (NVIDIA), and
  a CPU-only machine — picking the right backend per platform and skipping absent ones with a
  log line. Result JSON records platform + GPU name so runs are comparable across machines.
- `make test-benchmarks` passes with the new CI-safe tests and no model/data downloads.
