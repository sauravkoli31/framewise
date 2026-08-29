# Framewise — Scan Progress & ETA (Design Spec)

**Status:** Approved design (pending final user review) · **Date:** 2026-06-12

> A dedicated **Processing** screen that, per source and per video, shows which files are valid, a live progress bar, the current step, a step timeline with per-step durations, and an **adaptive ETA** that self-corrects from the run's own measured timings. Covers `refine` items 1–3.

---

## 1. Problem & Goals

Processing a source (scan → probe → frames → face detection → clustering) currently surfaces only the Activity monitor's running/recent/log view. Users can't see, per source/video: which files are valid, how far along it is, what step it's on, how long steps took, or **how much longer it will take**.

### Goals
- **Validity (item 1):** per source, classify discovered files as valid / invalid (with reason) / pending.
- **Adaptive ETA (item 2):** estimate remaining time per video and per source from frame counts × measured per-step rates, refined live as the run progresses.
- **Live progress (items 2–3):** a per-source progress bar + ETA, and per-video rows showing the current step and a **step timeline with each step's duration**.
- Read-only over the existing pipeline — **no pipeline/worker changes**.

### Non-Goals
- Changing sampling, detection, or clustering behaviour.
- Cross-run/persisted calibration (in-memory/recomputed only — "within-run").
- Parallelism modelling (the worker is single + serialized; ETA is a serial sum).
- SSE for progress (poll first; SSE is a later option, reusing the Activity pattern).

---

## 2. Pipeline facts this builds on (verified)

- Per-video job chain (priorities): **PROBE(10) → THUMBNAIL(20) → SAMPLE_FRAMES(30) → DETECT_FACES(40)**, then global **RECLUSTER(50)**. `SCAN_SOURCE` enqueues PROBE per discovered video.
- `Job` columns: `type, status(queued|running|done|failed), payload(json: video_id/source_id), created_at, started_at, finished_at`.
- **Validity** is decided at PROBE: success sets `Video.duration` (and codecs/playable); failure → `Video.status == error` with `Video.error`.
- **Detection-frame count** = `min(600, max(1, floor(duration / 2)))` (1 frame / 2 s, capped 600) — [`media/frames.py::sample_detection_frames`]. Preview frames are a fixed 15; thumbnail is 1.
- After SAMPLE_FRAMES, the **exact** count is the number of `DetectionFrame` rows for the video.
- `DETECT_FACES` (model inference per detection frame) is the dominant cost; on CoreML/CUDA it's far faster than CPU — which is exactly why ETA must adapt to measured rates, not fixed constants.

---

## 3. Architecture

A read-only progress layer:

```
Worker (unchanged) ── writes Job/Video/DetectionFrame/Face rows ──► retired embedded database
                                                                       │
   build_progress_snapshot(session)  ◄─── reads Job timings + Video + DetectionFrame
                                                                       │
                         GET /api/progress  ──poll ~1.5s──►  Processing screen (React)
```

New, focused units:
- `backend/framewise/jobs/progress.py` — `compute_rates(session)` + `build_progress_snapshot(session)` (pure, testable).
- `backend/framewise/api/routers/progress.py` — `GET /api/progress`.
- `frontend/src/app/Processing.tsx` + `frontend/src/components/SourceProgressCard.tsx` + `VideoStepTimeline.tsx` + a query hook + nav entry.

---

## 4. Validity classification (item 1)

Per video, derived from its PROBE job + `Video`:
- **pending** — PROBE not yet `done`/`failed`.
- **valid** — PROBE `done` and `Video.duration` is set (has a video stream).
- **invalid** — PROBE `failed`, or `Video.status == error` / `Video.error` set, or PROBE done but no `duration`. Carry `reason` (the `Video.error` text or "no video stream").

Per source: `{discovered, valid, invalid, pending}` counts + a list of invalid files `{filename, reason}`.

---

## 5. Adaptive ETA (item 2)

### 5.1 Rates (recomputed each snapshot from this run's completed jobs)
`compute_rates(session)` averages durations (`finished_at − started_at`) of `done` jobs:
- `detect_per_frame_s` = Σ(DETECT_FACES durations) ÷ Σ(their `DetectionFrame` counts).
- `sample_per_frame_s` = Σ(SAMPLE_FRAMES durations) ÷ Σ(frame counts).
- `probe_s`, `thumbnail_s`, `recluster_s` = mean durations of those job types.

Each falls back to a **seed default** until ≥1 sample exists (cold start). Seeds (nominal, self-correcting): `probe_s=1.5`, `thumbnail_s=1.0`, `sample_per_frame_s=0.35`, `detect_per_frame_s=0.5`, `recluster_s=2.0`. Seeds only affect the very first estimate; after the first video's jobs complete, rates reflect the actual machine/accelerator.

### 5.2 Per-video remaining estimate
For a not-`done` video, sum the estimated durations of the steps **not yet `done`**, using the best-known frame count:
- frames = `DetectionFrame` row count if sampled, else `min(600, max(1, floor(duration/2)))` if `duration` known (post-probe), else fall back to the source's median duration (pre-probe).
- step estimates: `probe_s`; `thumbnail_s`; `frames × sample_per_frame_s`; `frames × detect_per_frame_s`; `recluster_s` (charged once per video as an approximation of its share).
- a currently-`running` step contributes its estimate minus elapsed (floored at 0).

### 5.3 Per-source / total ETA
Single serialized worker ⇒ remaining work runs **sequentially**. Per-source `eta_seconds` = sum of that source's not-done videos' remaining estimates. `totals.eta_seconds` = sum across sources. (Assumption noted: a source's videos run consecutively; good enough for a progress ETA. Surface ETA as a coarse "~Xm Ys", never false precision.)

---

## 6. Progress snapshot (the API payload)

`build_progress_snapshot(session)` → `ok(...)`:
```
{
  "updated_at": <iso>,
  "rates": { detect_per_frame_s, sample_per_frame_s, probe_s, thumbnail_s, recluster_s, calibrated: bool },
  "totals": { sources, videos, done, in_progress, pending, invalid, percent_done, eta_seconds },
  "sources": [
    { "id", "label",
      "counts": { discovered, valid, invalid, pending, done },
      "percent_done", "eta_seconds",
      "invalid_files": [ { filename, reason } ],
      "videos": [
        { "id", "filename", "valid",
          "current_step": "DETECT_FACES" | null,
          "eta_seconds",
          "steps": [ { "name": "PROBE", "state": "done|running|pending|failed", "duration_s": <num|null> }, ... ] } ] } ]
}
```
`percent_done` per source = done-step-count ÷ total-step-count across its videos (step-weighted, so a long video in DETECT shows real progress, not just 0/1 per video).

---

## 7. Frontend — Processing screen

New route **`/processing`** + nav entry (follow the existing screen/nav pattern, dark-mode, TanStack Query, the project's virtualization helpers if a source has many videos):
- **Per-source card** (`SourceProgressCard`): label, overall progress bar, ETA badge ("~3m 20s left"), `valid / invalid / done` counts; an expandable **invalid files** list with reasons.
- **Per-video rows** (`VideoStepTimeline`): filename + a horizontal step timeline (Probe · Thumbnail · Frames · Detect · Cluster) where each step shows its state and **duration** (e.g. "Detect 4.2s"), the current step highlighted, and a per-video ETA.
- **Live:** `useProgress()` hook with `refetchInterval: 1500`. Empty state when nothing is processing. Humanize seconds + bytes via the existing `format` helpers.

---

## 8. Testing

- `compute_rates`: seeded `Job`+`DetectionFrame` rows → correct per-frame/per-step averages; cold-start returns seed defaults with `calibrated=false`.
- `build_progress_snapshot`: mixed states (pending/running/done/failed across the chain) → correct per-video `steps`/`current_step`/`eta_seconds`, per-source counts + `percent_done`, and `totals`. Invalid (probe-failed) video classified with reason. All-done → `eta_seconds≈0`, `percent_done=100`.
- `GET /api/progress`: 200 + envelope + shape (TestClient).
- Frontend: `Processing` render test with MSW-mocked `/api/progress` (active + idle + invalid-present); a step-timeline renders durations and highlights the current step.
- `make phase0` green.

---

## 9. Risks

| Risk | Mitigation |
|---|---|
| Cold-start ETA inaccurate (no rates yet) | Seed defaults + `calibrated:false` badge ("estimating…"); converges after the first video |
| Heterogeneous videos skew a single rate | Rates are per-frame (normalizes for length); acceptable for a coarse ETA |
| `RECLUSTER` is global, not per-video | Charge a flat `recluster_s` per remaining video as an approximation; documented |
| Source-consecutive assumption for per-source ETA | Total ETA is exact (serial sum); per-source is a good-enough split, shown coarsely |
| Polling load | One cheap aggregate query at 1.5 s; snapshot is pure SQL over indexed columns |
