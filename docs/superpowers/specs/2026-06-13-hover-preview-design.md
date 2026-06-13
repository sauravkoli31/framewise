# Hover Preview (YouTube-style) — Design Spec

**Date:** 2026-06-13
**Status:** Approved direction, pending spec review

**Goal:** When a user hovers a video card, play a small looping **animated-WebP** preview that samples the *entire* video timeline — lightweight, robust, and minimal storage (generated on demand for hovered videos only, then cached).

**Architecture:** A hovered card lazily requests a per-video preview. The backend assembles a looping low-res muted animated WebP from the frames the pipeline **already samples across the video**, caches it on disk keyed by the video's content hash, and serves it. Playback is a plain `<img>` swap — no `<video>` element, so no autoplay policy, codec negotiation, or MSE. No new DB column or migration.

**Tech stack:** FastAPI + **Pillow** (animated-WebP encode; bundles its own libwebp, so it's independent of the host ffmpeg build) + the existing pipeline's ffmpeg frame sampling; React + the existing `VideoCard` (frontend). The endpoint stays ml-free (Pillow + ORM only — PIL is not sklearn/onnxruntime/cv2).

> **Encoder note (why Pillow, not ffmpeg):** WebP is an *optional* ffmpeg codec that many builds omit — notably the standard Homebrew `ffmpeg` formula (no `libwebp`), so `-c:v libwebp` fails locally. Pillow ships libwebp in its wheel and produces animated WebP identically on macOS, Linux, and in Docker. `pillow` therefore moves from the ML extras to the **base dependencies** (it's small and not heavy-ML; the ml-free boot gate checks for sklearn/onnxruntime/cv2, which PIL is not).

---

## 1. Frame source (decided)
The `SAMPLE_FRAMES` pipeline step already extracts evenly-spaced `PreviewFrame`s across each video (today 15, currently unused in the UI). The hover WebP is **assembled from those stored frames** — no re-decoding the source video on hover.
- **Bump the preview-frame count 15 → 30** so the loop is smooth. (Those frames were already being stored and otherwise unused; this just adds ~15 small JPEGs per video during scan.)
- Change is local to `backend/framewise/media/handlers.py` (`sample_frames_video`) — extract the `15` into a `PREVIEW_FRAME_COUNT = 30` constant. New/re-scanned videos get 30; already-processed videos keep their 15 frames and still produce a (slightly choppier) preview until reprocessed — graceful, no backfill required.

## 2. Backend

### 2.1 Endpoint
`GET /api/videos/{id}/preview` → `image/webp` (async handler).
1. Load the video; **404** if missing or `deleted` (the card just keeps showing its thumbnail).
2. `ch = video.content_hash`; cache path `data_dir/previews/<ch>.webp`.
3. **Cache hit** (`dest.exists()`): return `FileResponse(dest, media_type="image/webp")` with long-lived cache headers.
4. **Cache miss:** gather the video's `PreviewFrame.image_sha` list ordered by `ts_seconds`. If empty (video not yet sampled), **404** `"preview not ready"`. Otherwise generate (§2.2), then return the bytes.

### 2.2 Generation (from stored frames, via Pillow)
A pure helper `media/preview.py: make_preview_webp(frame_jpeg_paths: list[Path]) -> bytes`:
- Open each `preview_frames/<sha>.jpg` (already on disk, in `ts` order) with Pillow, convert to RGB, and resize to `WIDTH` (≈320, aspect-preserving; usually a no-op since the frames are already 320px).
- Save them as a **single looping animated WebP** in memory: `frames[0].save(buf, format="WEBP", save_all=True, append_images=frames[1:], duration=<1000/PLAY_FPS>, loop=0, quality=<Q>, method=4)`. `duration` is the per-frame display time (≈10fps → 100ms); `loop=0` loops forever; no audio (WebP is silent). No subprocess.
- The endpoint then writes the returned bytes to `data_dir/previews/<ch>.webp` **atomically** (per-writer temp + `os.replace`, same as `save_image_bytes`).

### 2.3 Concurrency & safety
- The endpoint is `async`; generation runs in `run_in_threadpool` so the ffmpeg subprocess never blocks the event loop.
- A module-level `dict[content_hash → asyncio.Lock]` **dedups concurrent first-hovers** of the same video; after acquiring the lock, re-check `dest.exists()` (another request may have just finished). Distinct videos generate in parallel.
- Optional global cap: a small `asyncio.Semaphore` to bound simultaneous generations (defensive against a burst); default modest (e.g., 4).

### 2.4 Storage path helper
`artifact_path()` hardcodes `.jpg`, so previews get a tiny dedicated helper `preview_path(data_dir, content_hash) -> data_dir/previews/<content_hash>.webp` (reusing `is_valid_sha` for the hash). Previews are served by the dedicated endpoint, NOT the generic `/api/artifacts/{kind}/{sha}` route (keeps that route image/jpeg-only and untouched). `content_hash` is a sha256, so it auto-invalidates when a file's content changes and dedups byte-identical videos.

## 3. Frontend
`VideoCard` gains **hover-intent** preview behavior (a small `useHoverPreview` hook keeps the component clean):
- On `mouseenter`, start a ~**400ms** timer; on `mouseleave`, clear it (so a mouse-sweep across the grid never fires a request).
- When the timer fires, render a preview `<img src="/api/videos/{id}/preview">` **absolutely positioned over the thumbnail**; on its `load` event, fade it in; the WebP loops on its own. On `mouseleave`, unmount it (revert to the static thumbnail). On `error` (e.g. 404 "not ready"), do nothing — the thumbnail stays.
- **Skip entirely** when `window.matchMedia("(prefers-reduced-motion: reduce)")` matches, and on touch/no-hover devices (hover simply never fires). Lazy: the network request happens only on a deliberate, sustained hover.

## 4. Size & tuning
Only hovered videos ever generate a preview. Each WebP ≈ **100–300KB** at ≈320px wide, 30 frames, ≈10fps (~3s loop). A 248-video library, even if every card is hovered, stays well under ~75MB. `PREVIEW_FRAME_COUNT`, `WIDTH`, `PLAY_FPS`, `Q`, and the hover-intent delay are the tuning knobs (constants).

## 5. Units / file structure
**Backend**
- `backend/framewise/pyproject.toml` (modify) — move `pillow` from `[project.optional-dependencies]` (ML extras) to the base `dependencies` so the ml-free API/image has it.
- New `backend/framewise/media/preview.py` — `make_preview_webp(frame_paths) -> bytes` (the Pillow animated-WebP encode). One responsibility, independently testable, no subprocess.
- New `backend/framewise/contracts/paths.py` addition — `preview_path(data_dir, content_hash)`.
- New `backend/framewise/api/routers/preview.py` — the `GET /videos/{id}/preview` endpoint + the module-level per-hash dedup lock + the `run_in_threadpool` call; registered in `app.py` with prefix `/api` (kept separate from `stream.py` because its handler is `async` with module-level lock state, unlike `stream.py`'s sync handlers).
- Modify `backend/framewise/media/handlers.py` — `PREVIEW_FRAME_COUNT = 30`.

**Frontend**
- New `frontend/src/hooks/useHoverPreview.ts` — hover-intent timer + reduced-motion guard, returns `{ active, bind }`.
- Modify `frontend/src/components/VideoCard.tsx` — overlay the preview `<img>` driven by the hook.

## 6. Testing
**Backend** (skip if ffmpeg not on PATH, like the other media tests):
- `make_preview_webp` over a few sample JPEGs returns valid **animated** WebP bytes (RIFF/WEBP magic + `ANIM` chunk present).
- `GET /preview`: first call generates + writes the cache file (200, `image/webp`); second call serves from cache without regenerating (assert the file's mtime is unchanged, or that generation ran once).
- `GET /preview` **404** for a missing/deleted video, and for a video with no `PreviewFrame`s yet ("not ready").
- Generation runs off the event loop (the handler awaits `run_in_threadpool`).
**Frontend**:
- Hover-intent: `mouseenter` + advance fake timers past the delay → the preview `<img>` mounts with the right `src`; `mouseleave` before the delay → no preview, no request.
- `prefers-reduced-motion` → hovering never mounts the preview.
**Gate:** `make phase0` stays green; the preview endpoint imports only ffmpeg/ORM, so the API still boots ml-free (docker-smoke/egress).

## 7. Non-goals
- No audio, no scrub-to-seek (hover plays the montage; it doesn't track mouse-x), no `<video>` element.
- No pre-generation during scan (on-demand only), no background warming.
- No new DB column or migration (cache is a derived, regenerable file keyed by content hash).
- No change to the generic `/api/artifacts` route.

## 8. Risks
- **First-hover latency:** assembling from stored JPEGs is sub-second, but a very long video's frames + encode could take ~1s; the thumbnail stays visible underneath until the WebP loads, so there's no broken state. The hover-intent delay keeps generation off fly-over hovers.
- **Stale frames for old videos:** videos processed before the 15→30 bump produce a choppier preview until reprocessed — acceptable; no forced backfill.
- **WebP encoder portability:** solved by using Pillow (bundles libwebp) instead of the host ffmpeg, whose `libwebp` is optional and often absent (e.g. Homebrew's ffmpeg). `pillow` becomes a base dependency; the ml-free boot gate still passes (PIL ≠ sklearn/onnxruntime/cv2). The Docker image's base-deps install must therefore include Pillow (automatic once it's in `dependencies`).
- **Generation stampede:** mitigated by the hover-intent delay, the per-hash dedup lock, and the optional global semaphore.
