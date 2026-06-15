# Sample-Frames Keyframe Extraction — Design

**Date:** 2026-06-15
**Status:** Approved (brainstorming) → ready for implementation plan
**Owner:** Framewise

## Problem

`SAMPLE_FRAMES` is the single most expensive pipeline step — **44.0% of total processing time** (5594 s over a 272-video / 160k-face run; ~20.6 s/video). The cost comes from how `framewise.media.frames.sample_detection_frames` extracts frames:

- It computes ~600 evenly-spaced timestamps and spawns **one `ffmpeg` process per timestamp** (`_grab`), each independently opening the file, parsing headers, input-seeking (`-ss`), decoding from the nearest keyframe to the target, scaling to 1280px, and JPEG-encoding.
- A `ThreadPoolExecutor` (≤8 workers) runs them in parallel, but the job still pays **~600 process spawns + 600 seeks + 600 partial decodes per video**.

Downstream coupling that constrains the fix: the detection JPEGs are **persisted content-addressed** and reused — `detect_faces` reloads them with `cv2.imread` ([faces/handlers.py:54](../../../backend/framewise/faces/handlers.py)) and `hero.py` reads them for the review hero ([faces/hero.py:114](../../../backend/framewise/faces/hero.py)). So any new strategy must still leave 1280px detection JPEGs on disk and preserve the `list[(ts, sha)]` output contract.

### Latent coverage bug (in scope to fix as a side effect)

With `fps_cap=0.5` (step = 2 s) and `max_frames=600`, the generated timestamps are `i*2 + 1` for `i in 0..599`, which span only the **first ~1200 s (20 min)** of a video. For videos longer than 20 minutes, detection today **never samples the back half**. Measured sample durations were 27–96 min — so this affects most real content. The new strategy spreads frames across the *whole* duration, which should *improve* recall on long videos (the baseline diff may legitimately show *more* faces found — expected and acceptable).

## Goals

1. Replace the ~600-process-per-video extraction with **one keyframe-anchored, hardware-accelerated `ffmpeg` pass per video**.
2. Cut both the 44% extraction slice and (via fewer frames) the 39% detection slice.
3. Preserve the `sample_detection_frames(...) -> list[(ts, sha)]` contract so callers and downstream are untouched.
4. Gate the sampling change on a baseline-diff validation harness (no meaningful drop in distinct identities).

## Non-goals (out of scope)

- The `recluster` O(N²) issue (separate follow-up).
- Remote offload of frame extraction (videos live on the local box; shipping full files is not worth it).
- In-process decoders (PyAV/decord). The win comes from process-count + keyframe decode, not from decoding in-process; we keep the dependency surface flat (ffmpeg subprocess only).
- Changing `sample_preview_frames` (UI hover-scrub thumbnails) — unaffected.

## Empirical grounding

`ffmpeg -hwaccels` on the production Mac (M2 Pro, ffmpeg 8.1.1) reports exactly one method: **`videotoolbox`**. Keyframe density on sample videos:

| video | duration | GOP (keyframe interval) | est. total keyframes |
|---|---|---|---|
| RKPrime | 27 min | 3.75 s | ~436 |
| PureTaboo (Codi) | 54 min | 10.0 s | ~323 |
| Hoppers | 96 min | 4.88 s | ~1182 |
| PureTaboo (Destiny) | 44 min | 10.0 s | ~264 |

Keyframe density (0.1–0.27 kf/s) is in the same ballpark as — or sparser than — today's 0.5 fps. So keyframe-anchored sampling typically yields **fewer** frames than today (a real detection-side win), and keyframes are clean, non-motion-blurred frames (good detection inputs).

## Design

### Extraction strategy

A single `ffmpeg` invocation per video that decodes **only keyframes** and streams them back without temp files:

```
ffmpeg -hide_banner -nostdin [HWACCEL] -skip_frame nokey -i <path> \
       -an -fps_mode passthrough \
       -vf "scale=<width>:-2,showinfo" \
       -f image2pipe -vcodec mjpeg pipe:1
```

- `-skip_frame nokey` makes the decoder skip non-keyframes entirely — no inter-frame decode work.
- `showinfo` (a filter) prints each *output* frame's `pts_time` to **stderr** in decode order.
- `-f image2pipe -vcodec mjpeg pipe:1` concatenates the JPEGs to **stdout** in the same order.
- We split stdout on JPEG markers — each frame starts with SOI `FF D8` and ends with EOI `FF D9` — and pair the Nth JPEG with the Nth `pts_time` parsed from stderr. ffmpeg emits both streams in the same decode order, so pairing by index is correct.
- One process spawn per video; each JPEG is content-addressed via the existing `save_image_bytes`, exactly as today.

**Why pipe + marker-split rather than a temp dir:** avoids a disk round-trip (ffmpeg → temp JPEG → re-read → content-addressed write). The content-addressing path stays identical to today. (Accepted at design review; temp-dir output is the documented fallback if marker-splitting proves fragile in practice.)

### Frame-selection policy

Defaults (all remain function parameters / env-tunable, like today):

- **Cap = 600** (unchanged max). If keyframe count > cap, thin to 600 by **nearest-even-timestamp** selection across the whole duration.
- **Between floor and cap:** use keyframes as-is — this is where the detection-side win comes from (e.g. the 44-min video drops 600→264 frames).
- **Floor** (protects short / sparse-GOP videos): target ≥ 1 frame / 4 s, capped at 30 for very short clips — i.e. `floor = min(round(duration / 4), 30)`. If keyframe count < floor, top up with evenly-spaced linear `fps` frames so brief videos still get dense coverage.

Selection is a **pure function** of `(keyframe_timestamps, duration, cap, floor_step, floor_max)` returning the list of timestamps to keep (and, for top-up, the extra linear timestamps to extract). This keeps it unit-testable without ffmpeg.

### Two-phase flow

1. **Probe keyframe timestamps** — `ffprobe -select_streams v:0 -skip_frame nokey -show_entries frame=pts_time` (demux-only, no decode; cheap). Yields the keyframe timestamp list.
2. **Decide** the keep-set via the selection policy (cap thinning / floor top-up).
3. **Extract** — the single keyframe `ffmpeg` pass above. If the keep-set is the full keyframe set (common), keep all piped frames; if thinned, keep only the frames whose `pts_time` is in the keep-set (matched by nearest timestamp). Linear top-up frames (sparse-GOP / short videos) are extracted with a small supplementary `fps`-filter pass.

(Implementation may merge phases 1 and 3 where it's cleaner — e.g. always decode all keyframes, since keyframe decode is cheap, then keep the selected subset — provided the selection policy and output contract are preserved.)

### Hardware-accel config & fallback

- Detect available methods once (cache `ffmpeg -hwaccels`); on this Mac that's `videotoolbox`.
- Env override `FRAMEWISE_FFMPEG_HWACCEL=auto|none|<name>`, default `auto` (use the detected best; `none` forces software).
- On a hwaccel failure for a given video, **automatically retry that video in software** and log it. Never fail the job over hwaccel.

### Output contract (unchanged)

`sample_detection_frames(path, duration, data_dir, *, fps_cap?, max_frames?, width?) -> list[(ts: float, sha: str)]`, timestamps ascending, JPEGs persisted as `ArtifactKind.DETECTION`. `media/handlers.py` and `detect_faces` need no change.

## Validation harness

A standalone script under `benchmarks/` (alongside the existing clustering harness) that, given the live baseline DB (`~/.framewise-remote/data`) and the new code, re-samples + re-detects a representative subset (~20–30 videos spanning short/long and sparse/dense GOP) and reports **per video**, old vs new:

- faces found,
- distinct clusters,
- wall-time for `sample` and for `detect`.

**Acceptance:** no meaningful drop in distinct identities (per-video and aggregate); materially better sample + detect wall-time. Run before merge. If quality regresses, raise the floor / cap and re-run.

## Testing

- **Marker-split** — synthetic concatenated JPEG byte stream (multiple `FF D8 … FF D9`), assert correct frame boundaries and count, including a trailing-partial-data guard.
- **Selection policy** (pure function) — cap thinning (dense keyframes → ≤600 evenly spaced), floor top-up (sparse GOP / short video → linear fill to floor), pass-through (count between floor and cap).
- **Hwaccel fallback** — mock a hwaccel subprocess failure, assert software retry happens and the job succeeds.
- **Contract regression** — existing `sample_detection_frames` tests stay green (ascending timestamps, persisted JPEGs, `(ts, sha)` shape).
- **`showinfo` pts parsing** — parse a captured stderr sample, assert ordered `pts_time` extraction.

## Risks & mitigations

- **Frame selection changes which faces are found** → the baseline-diff harness is the gate; defaults err toward coverage (cap unchanged, floor protects short clips).
- **Marker-splitting fragility** (embedded JPEG thumbnails, partial reads) → documented temp-dir fallback; tests cover boundary cases.
- **`pts_time` ↔ JPEG ordering drift** → both come from one ffmpeg pass in decode order; pairing by index is robust. Tests lock the assumption.
- **hwaccel↔scale quirks** (videotoolbox + `scale`) → software fallback per video; `FRAMEWISE_FFMPEG_HWACCEL=none` escape hatch.

## Validation outcome & decision (2026-06-16)

Built as designed and validated against the live 272-video baseline via `benchmarks/validate_keyframe_sampling.py`. Measured on a 20-video sample (CoreML local detection):

- **Speed (the win):** keyframe extraction ≈ **1 s/video vs the ~20.6 s/video baseline (~19×)** on the 44% bottleneck.
- **Coverage:** **61% fewer faces** (11095 → 4312) and **identity recall = 86.9%** (319/367 baseline people re-captured; this is a *lower bound* — the denominator is fragmentation-inflated, so true people-recall is higher, but the drop is real).

A timing experiment settled two design questions empirically:
- **Hardware decode is harmful for *full* decode** (videotoolbox ~5× slower than software at `fps=0.5`), but **helps the keyframe path** (decodes few frames): keyframe hw 0.7–2.2 s vs sw 1.0–2.4 s. So hwaccel stays for keyframe extraction; it would have been wrong for an fps-decode design.
- **fps single-pass (software)** would give ~100% recall at ~8–16 s/video (~1.5–2.5× over baseline) — the quality-preserving alternative.

**Decision (owner):** ship **keyframe-only as built**, accepting the ~87% recall / fewer-faces tradeoff in exchange for the ~19× speedup. The lost coverage is dominated by brief/background appearances and unseen camera angles of people still captured. If completeness ever matters more than speed, the drop-in alternative is the fps single-pass extractor (drop `-skip_frame nokey`, use `-vf fps=<rate>`, no hwaccel) — the `select`/`split`/`showinfo` plumbing already supports it.
