# Hover Preview Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On card hover, play a small looping animated-WebP preview that samples the whole video — generated on demand from already-sampled frames, cached on disk, served by a dedicated endpoint.

**Architecture:** A new async endpoint assembles a muted, low-res, looping animated WebP from the video's existing `PreviewFrame` JPEGs (via ffmpeg image2pipe), caches it at `data_dir/previews/<content_hash>.webp`, and serves it. The frontend lazily loads it into an `<img>` overlay on a 400ms hover-intent. No `<video>`, no DB migration.

**Tech Stack:** FastAPI + ffmpeg/libwebp (backend); React + the existing `VideoCard` (frontend). pytest + TestClient; vitest + fake timers.

**Spec:** `docs/superpowers/specs/2026-06-13-hover-preview-design.md`

**Commands:** backend tests `cd backend && .venv/bin/pytest <path> -v`; frontend `cd frontend && npx tsc -b` / `npx vitest run <path>`; gate `make phase0`.

---

## File Structure
**Backend**
- `backend/framewise/contracts/paths.py` (modify) — add `preview_path(data_dir, content_hash)`.
- `backend/framewise/media/preview.py` (create) — `make_preview_webp(frame_paths) -> bytes` (ffmpeg encode). One responsibility.
- `backend/framewise/api/routers/preview.py` (create) — `GET /videos/{id}/preview` (async, per-hash dedup lock, threadpool).
- `backend/framewise/api/app.py` (modify) — register the preview router.
- `backend/framewise/media/handlers.py` (modify) — `PREVIEW_FRAME_COUNT = 30`.

**Frontend**
- `frontend/src/hooks/useHoverPreview.ts` (create) — hover-intent timer + reduced-motion guard.
- `frontend/src/components/VideoCard.tsx` (modify) — preview `<img>` overlay driven by the hook.

---

### Task 1: `preview_path` helper

**Files:**
- Modify: `backend/framewise/contracts/paths.py`
- Test: `backend/tests/test_preview_path.py`

- [ ] **Step 1: Write the failing test.** Create `backend/tests/test_preview_path.py`:
```python
import pytest
from pathlib import Path
from framewise.contracts.paths import preview_path


def test_preview_path_builds_webp_under_previews(tmp_path):
    ch = "a" * 64
    assert preview_path(tmp_path, ch) == Path(tmp_path) / "previews" / f"{ch}.webp"


def test_preview_path_rejects_bad_hash(tmp_path):
    with pytest.raises(ValueError):
        preview_path(tmp_path, "../etc/passwd")
```

- [ ] **Step 2: Run it — fails.** `cd backend && .venv/bin/pytest tests/test_preview_path.py -v` → ImportError (`preview_path` undefined).

- [ ] **Step 3: Implement.** In `backend/framewise/contracts/paths.py`, add after `artifact_path`:
```python
def preview_path(data_dir, content_hash: str) -> Path:
    """On-disk cache location for a video's hover-preview WebP, keyed by the
    video's content hash. Validates the hash (it names a file) to prevent path
    traversal."""
    if not is_valid_sha(content_hash):
        raise ValueError("invalid content hash")
    return Path(data_dir) / "previews" / f"{content_hash}.webp"
```

- [ ] **Step 4: Run it — passes.** `cd backend && .venv/bin/pytest tests/test_preview_path.py -v` → 2 passed.

- [ ] **Step 5: Commit.**
```bash
git add backend/framewise/contracts/paths.py backend/tests/test_preview_path.py
git commit -m "feat(media): preview_path helper (previews/<hash>.webp)"
```

---

### Task 2: `make_preview_webp` encoder (Pillow) + `pillow` as a base dependency

**Files:**
- Modify: `backend/pyproject.toml`
- Create: `backend/framewise/media/preview.py`
- Test: `backend/tests/test_preview_encode.py`

> **Why Pillow, not ffmpeg:** WebP is an optional ffmpeg codec that many builds omit (notably Homebrew's `ffmpeg`, which has no `libwebp`), so `-c:v libwebp` fails on the dev machine and any host without it. Pillow bundles its own libwebp and produces animated WebP everywhere (macOS, Linux, Docker). PIL is not an ML lib, so the API still boots ml-free.

- [ ] **Step 1: Move `pillow` to base dependencies.** In `backend/pyproject.toml`, delete the `"pillow>=10.0",` line from the `[project.optional-dependencies]` ML group and add `"pillow>=10.0",` to the base `[project]` `dependencies = [ ... ]` list. Verify: `cd backend && .venv/bin/python -c "import PIL, sys; print('PIL', PIL.__version__); print('ml-free:', not any(m in sys.modules for m in ('sklearn','onnxruntime','cv2')))"` → prints a version and `ml-free: True`.

- [ ] **Step 2: Write the failing test.** Create `backend/tests/test_preview_encode.py` (input JPEGs are made with Pillow — no ffmpeg, so this never skips):
```python
from pathlib import Path

import pytest
from PIL import Image

from framewise.media.preview import make_preview_webp


def _jpeg(path: Path, color: str) -> None:
    Image.new("RGB", (320, 180), color).save(path, format="JPEG")


def test_make_preview_webp_returns_animated_webp(tmp_path):
    paths = []
    for i, c in enumerate(["red", "green", "blue", "yellow"]):
        p = tmp_path / f"f{i}.jpg"; _jpeg(p, c); paths.append(p)
    data = make_preview_webp(paths)
    # WebP container magic + animation marker.
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    assert b"ANIM" in data


def test_make_preview_webp_empty_raises():
    with pytest.raises(ValueError):
        make_preview_webp([])
```

- [ ] **Step 3: Run it — fails.** `cd backend && .venv/bin/pytest tests/test_preview_encode.py -v` → ImportError (`make_preview_webp` undefined).

- [ ] **Step 4: Implement.** Create `backend/framewise/media/preview.py`:
```python
"""Assemble a looping, muted, low-res animated WebP from a video's already-
sampled preview-frame JPEGs, using Pillow. Pillow bundles its own libwebp, so
this works regardless of the host ffmpeg build (many omit libwebp). PIL is not
an ML lib, so the API still boots ml-free. No subprocess."""
import io
from pathlib import Path

from PIL import Image

PLAY_FPS = 10      # loop playback rate (display fps)
WIDTH = 320        # output width; height auto (keeps aspect)
QUALITY = 50       # WebP quality (0..100); 50 balances size/quality
_FRAME_MS = max(1, round(1000 / PLAY_FPS))   # per-frame display duration


def make_preview_webp(frame_jpeg_paths: list[Path]) -> bytes:
    """Encode the ordered JPEG frames into one looping animated WebP and return
    its bytes. Raises ValueError if no frames."""
    if not frame_jpeg_paths:
        raise ValueError("no frames to encode")
    frames: list[Image.Image] = []
    for p in frame_jpeg_paths:
        im = Image.open(p).convert("RGB")
        if im.width != WIDTH:
            height = max(1, round(im.height * WIDTH / im.width))
            im = im.resize((WIDTH, height))
        frames.append(im)
    buf = io.BytesIO()
    frames[0].save(buf, format="WEBP", save_all=True, append_images=frames[1:],
                   duration=_FRAME_MS, loop=0, quality=QUALITY, method=4)
    data = buf.getvalue()
    if not data:
        raise RuntimeError("Pillow produced an empty webp")
    return data
```

- [ ] **Step 5: Run it — passes.** `cd backend && .venv/bin/pytest tests/test_preview_encode.py -v` → 2 passed.

- [ ] **Step 6: Commit.**
```bash
git add backend/pyproject.toml backend/framewise/media/preview.py backend/tests/test_preview_encode.py
git commit -m "feat(media): make_preview_webp via Pillow + pillow as base dep"
```

---

### Task 3: `GET /api/videos/{id}/preview` endpoint

**Files:**
- Create: `backend/framewise/api/routers/preview.py`
- Modify: `backend/framewise/api/app.py`
- Test: `backend/tests/test_api_preview.py`

- [ ] **Step 1: Write the failing test.** Create `backend/tests/test_api_preview.py`:
```python
from pathlib import Path

from PIL import Image
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.contracts.paths import ArtifactKind, artifact_path, preview_path
from framewise.db.models import Base, Source, Video, PreviewFrame
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(data_dir))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng, data_dir


def _write_preview_frame(data_dir: Path, sha: str, color: str) -> None:
    """Write a real JPEG to the preview_frames artifact path so the endpoint can
    read it back during generation."""
    dest = artifact_path(data_dir, ArtifactKind.PREVIEW, sha)
    dest.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 180), color).save(dest, format="JPEG")


def _seed(eng, data_dir, *, with_frames=True) -> int:
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/v", content_hash="a" * 64,
                  filename="v.mp4", status="ready")
        s.add(v); s.flush()
        if with_frames:
            for i, (sha, color) in enumerate([("1" * 64, "red"), ("2" * 64, "green"),
                                              ("3" * 64, "blue")]):
                _write_preview_frame(data_dir, sha, color)
                s.add(PreviewFrame(video_id=v.id, ts_seconds=float(i), image_sha=sha))
        s.commit()
        return v.id


def test_preview_generates_and_caches(monkeypatch, tmp_path):
    client, eng, data_dir = _client(monkeypatch, tmp_path)
    vid = _seed(eng, data_dir)
    r = client.get(f"/api/videos/{vid}/preview")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/webp"
    assert r.content[:4] == b"RIFF" and r.content[8:12] == b"WEBP"
    cache = preview_path(data_dir, "a" * 64)
    assert cache.exists()
    mtime = cache.stat().st_mtime
    # second request is served from cache (no regeneration)
    r2 = client.get(f"/api/videos/{vid}/preview")
    assert r2.status_code == 200 and r2.content[:4] == b"RIFF"
    assert cache.stat().st_mtime == mtime


def test_preview_404_for_missing_video(monkeypatch, tmp_path):
    client, eng, data_dir = _client(monkeypatch, tmp_path)
    assert client.get("/api/videos/9999/preview").status_code == 404


def test_preview_404_when_no_frames_yet(monkeypatch, tmp_path):
    client, eng, data_dir = _client(monkeypatch, tmp_path)
    vid = _seed(eng, data_dir, with_frames=False)
    assert client.get(f"/api/videos/{vid}/preview").status_code == 404
```

- [ ] **Step 2: Run it — fails.** `cd backend && .venv/bin/pytest tests/test_api_preview.py -v` → 404s on all (router missing).

- [ ] **Step 3: Implement the router.** Create `backend/framewise/api/routers/preview.py`:
```python
"""On-demand hover-preview WebP. Generates a looping animated WebP from a video's
already-sampled preview frames the first time it's requested, caches it on disk
(keyed by content hash), and serves the cache thereafter. Pillow + ORM only — no
heavy-ML imports (sklearn/onnxruntime/cv2), so the API still boots ml-free."""
import asyncio
import os
import uuid
from collections import defaultdict
from pathlib import Path

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import select

from framewise.api.deps import get_engine
from framewise.config import get_settings
from framewise.contracts.envelope import error
from framewise.contracts.paths import ArtifactKind, artifact_path, preview_path
from framewise.db.models import PreviewFrame, Video
from framewise.db.session import make_session_factory
from framewise.media.preview import make_preview_webp

router = APIRouter()

# Dedup concurrent first-hovers of the same video. defaultdict creates a lock on
# first access; distinct content hashes generate in parallel.
_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
_CACHE_HEADERS = {"Cache-Control": "public, max-age=86400"}


def _load(video_id: int):
    """(content_hash, [frame_shas]) for a live video, or (None, None)."""
    with make_session_factory(get_engine())() as s:
        try:
            v = s.get(Video, video_id)
        except (OverflowError, ValueError):
            return None, None
        if v is None or v.deleted:
            return None, None
        shas = [row[0] for row in s.execute(
            select(PreviewFrame.image_sha)
            .where(PreviewFrame.video_id == video_id)
            .order_by(PreviewFrame.ts_seconds)).all()]
        return v.content_hash, shas


def _generate(frame_paths: list[Path], dest: Path) -> bytes:
    data = make_preview_webp(frame_paths)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f"{dest.name}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_bytes(data)
        os.replace(tmp, dest)        # atomic
    finally:
        tmp.unlink(missing_ok=True)
    return data


@router.get("/videos/{video_id}/preview",
            responses={200: {"description": "Animated WebP hover preview"},
                       404: {"description": "Video unavailable or preview not ready"}})
async def preview(video_id: int):
    data_dir = get_settings().data_dir
    content_hash, shas = await run_in_threadpool(_load, video_id)
    if content_hash is None:
        return JSONResponse(error("not_found", "video not available"), status_code=404)
    try:
        dest = preview_path(data_dir, content_hash)
    except ValueError:
        return JSONResponse(error("bad_hash", "invalid content hash"), status_code=404)
    if dest.exists():
        return FileResponse(str(dest), media_type="image/webp", headers=_CACHE_HEADERS)
    if not shas:
        return JSONResponse(error("not_ready", "preview not ready"), status_code=404)
    async with _locks[content_hash]:
        if dest.exists():                      # another request finished while we waited
            return FileResponse(str(dest), media_type="image/webp", headers=_CACHE_HEADERS)
        frame_paths = [artifact_path(data_dir, ArtifactKind.PREVIEW, sha) for sha in shas]
        data = await run_in_threadpool(_generate, frame_paths, dest)
    return Response(content=data, media_type="image/webp", headers=_CACHE_HEADERS)
```

- [ ] **Step 4: Register the router.** In `backend/framewise/api/app.py`, after the `library_router` include block (and before the SPA mount), add:
```python
    from framewise.api.routers import preview as preview_router
    app.include_router(preview_router.router, prefix="/api")
```

- [ ] **Step 5: Run it — passes.** `cd backend && .venv/bin/pytest tests/test_api_preview.py -v` → 3 passed.

- [ ] **Step 6: Verify ml-free.** `cd backend && .venv/bin/python -c "import framewise.api.routers.preview, sys; print('sklearn' in sys.modules, 'onnxruntime' in sys.modules, 'cv2' in sys.modules)"` → `False False False`.

- [ ] **Step 7: Commit.**
```bash
git add backend/framewise/api/routers/preview.py backend/framewise/api/app.py backend/tests/test_api_preview.py
git commit -m "feat(api): GET /api/videos/{id}/preview — on-demand cached webp"
```

---

### Task 4: Bump preview-frame sampling 15 → 30

**Files:**
- Modify: `backend/framewise/media/handlers.py`
- Test: update whichever existing test asserts the preview-frame count (find it in Step 1).

- [ ] **Step 1: Find any existing assertion of the count.** Run:
```bash
cd backend && grep -rnE "PreviewFrame|preview_frames|, 15," tests framewise/media/handlers.py | grep -v __pycache__
```
Note the line in `handlers.py` (`sample_preview_frames(Path(v.abs_path), dur, 15, DATA_DIR)`) and any test asserting a count of 15 preview frames (e.g. a pipeline integration test).

- [ ] **Step 2: Add the constant + wire it.** In `backend/framewise/media/handlers.py`, add near the top (after `DATA_DIR = get_settings().data_dir`):
```python
# Frames sampled evenly across each video, reused to build the on-demand hover
# preview (the more frames, the smoother the loop). Tunable.
PREVIEW_FRAME_COUNT = 30
```
Then change the call in `sample_frames_video` from:
```python
        for ts, sha in frames_mod.sample_preview_frames(Path(v.abs_path), dur, 15, DATA_DIR):
```
to:
```python
        for ts, sha in frames_mod.sample_preview_frames(Path(v.abs_path), dur, PREVIEW_FRAME_COUNT, DATA_DIR):
```

- [ ] **Step 3: Update the count assertion (if Step 1 found one).** If an integration test asserts `== 15` preview frames (or `len(...) == 15`) for a processed video, change the expected value to `30`. If Step 1 found NO such assertion, add a focused test to `backend/tests/test_media_handlers_preview_count.py`:
```python
import framewise.media.handlers as handlers


def test_preview_frame_count_default():
    assert handlers.PREVIEW_FRAME_COUNT == 30
```

- [ ] **Step 4: Run the affected tests.** `cd backend && .venv/bin/pytest tests/ -k "pipeline or preview or handler" -v` → all pass (or skip without ffmpeg). If a real pipeline integration test exists, run it specifically and confirm it now sees 30 frames.

- [ ] **Step 5: Commit.**
```bash
git add backend/framewise/media/handlers.py backend/tests/
git commit -m "feat(media): sample 30 preview frames for smoother hover preview"
```

---

### Task 5: `useHoverPreview` hook

**Files:**
- Create: `frontend/src/hooks/useHoverPreview.ts`
- Test: `frontend/src/hooks/__tests__/useHoverPreview.test.ts`

- [ ] **Step 1: Write the failing test.** Create `frontend/src/hooks/__tests__/useHoverPreview.test.ts`:
```ts
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useHoverPreview } from "../useHoverPreview";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

test("activates only after the hover-intent delay", () => {
  const { result } = renderHook(() => useHoverPreview());
  expect(result.current.active).toBe(false);
  act(() => result.current.handlers.onMouseEnter());
  act(() => vi.advanceTimersByTime(399));
  expect(result.current.active).toBe(false);
  act(() => vi.advanceTimersByTime(1));
  expect(result.current.active).toBe(true);
});

test("leaving before the delay cancels activation", () => {
  const { result } = renderHook(() => useHoverPreview());
  act(() => result.current.handlers.onMouseEnter());
  act(() => vi.advanceTimersByTime(200));
  act(() => result.current.handlers.onMouseLeave());
  act(() => vi.advanceTimersByTime(500));
  expect(result.current.active).toBe(false);
});

test("does not activate under reduced motion", () => {
  const original = window.matchMedia;
  window.matchMedia = ((q: string) => ({
    matches: true, media: q, onchange: null,
    addEventListener() {}, removeEventListener() {},
    addListener() {}, removeListener() {}, dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  const { result } = renderHook(() => useHoverPreview());
  act(() => result.current.handlers.onMouseEnter());
  act(() => vi.advanceTimersByTime(1000));
  expect(result.current.active).toBe(false);
  window.matchMedia = original;
});
```

- [ ] **Step 2: Run it — fails.** `cd frontend && npx vitest run src/hooks/__tests__/useHoverPreview.test.ts` → cannot resolve `../useHoverPreview`.

- [ ] **Step 3: Implement.** Create `frontend/src/hooks/useHoverPreview.ts`:
```ts
import { useCallback, useEffect, useRef, useState } from "react";

const DELAY_MS = 400;

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true
  );
}

/**
 * Hover-intent for card previews. `active` flips true only after the pointer
 * rests on the element for DELAY_MS (so a mouse-sweep across a grid never fires),
 * and never under prefers-reduced-motion. Spread `handlers` onto the card.
 */
export function useHoverPreview() {
  const [active, setActive] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clear = useCallback(() => {
    if (timer.current) {
      clearTimeout(timer.current);
      timer.current = null;
    }
  }, []);

  const onMouseEnter = useCallback(() => {
    if (prefersReducedMotion()) return;
    clear();
    timer.current = setTimeout(() => setActive(true), DELAY_MS);
  }, [clear]);

  const onMouseLeave = useCallback(() => {
    clear();
    setActive(false);
  }, [clear]);

  useEffect(() => clear, [clear]);

  return { active, handlers: { onMouseEnter, onMouseLeave } };
}
```

- [ ] **Step 4: Run it — passes.** `cd frontend && npx vitest run src/hooks/__tests__/useHoverPreview.test.ts` → 3 passed.

- [ ] **Step 5: Commit.**
```bash
git add frontend/src/hooks/useHoverPreview.ts frontend/src/hooks/__tests__/useHoverPreview.test.ts
git commit -m "feat(ui): useHoverPreview hover-intent hook"
```

---

### Task 6: Preview overlay in `VideoCard`

**Files:**
- Modify: `frontend/src/components/VideoCard.tsx`
- Test: `frontend/src/components/__tests__/VideoCard.test.tsx` (add a test)

- [ ] **Step 1: Add the failing test.** Append to `frontend/src/components/__tests__/VideoCard.test.tsx` (keep the existing imports; add `act`, `fireEvent`, `vi` if not already imported — the file imports from `@testing-library/react` and `vitest`):
```tsx
import { act, fireEvent } from "@testing-library/react";
import { vi } from "vitest";

test("shows a hover-preview overlay after the hover-intent delay, removes it on leave", () => {
  vi.useFakeTimers();
  render(<MemoryRouter><VideoCard card={base} /></MemoryRouter>);
  const link = screen.getByRole("link");
  expect(screen.queryByTestId("hover-preview")).toBeNull();
  fireEvent.mouseEnter(link);
  act(() => vi.advanceTimersByTime(400));
  const pv = screen.getByTestId("hover-preview") as HTMLImageElement;
  expect(pv.src).toContain("/api/videos/3/preview");
  fireEvent.mouseLeave(link);
  expect(screen.queryByTestId("hover-preview")).toBeNull();
  vi.useRealTimers();
});
```
(`base` is the existing fixture in that file with `id: 3`.)

- [ ] **Step 2: Run it — fails.** `cd frontend && npx vitest run src/components/__tests__/VideoCard.test.tsx` → the new test fails (`hover-preview` not found).

- [ ] **Step 3: Implement.** Edit `frontend/src/components/VideoCard.tsx` to: import the hook + `useEffect`/`useState`, spread the hover handlers on the `<Link>`, and render the preview `<img>` overlay directly AFTER the thumbnail block (so the gradient, face-dots, duration, and status chips still layer on top). The full file:
```tsx
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import type { VideoCard as Card } from "../lib/api/models";
import { artifactUrl, formatBytes, formatDuration } from "../lib/format";
import { useHoverPreview } from "../hooks/useHoverPreview";
import { FaceDots } from "./FaceDots";
import { StatusChip } from "./StatusChip";

export function VideoCard({ card }: { card: Card }) {
  const thumb = artifactUrl("thumbnails", card.thumb_sha);
  const dur = formatDuration(card.duration);
  const size = formatBytes(card.size);
  const { active, handlers } = useHoverPreview();
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    if (!active) setLoaded(false);
  }, [active]);
  return (
    <Link to={`/library/${card.id}`} className="group block" {...handlers}>
      <div className="relative aspect-[3/4] overflow-hidden rounded-[10px] border border-border bg-tile transition group-hover:-translate-y-1 group-hover:border-hair2">
        {thumb
          ? <img src={thumb} alt={card.filename} loading="lazy" className="h-full w-full object-cover" />
          : <div className="grid h-full w-full place-items-center text-[13px] text-muted-foreground">no preview</div>}
        {active && (
          <img
            data-testid="hover-preview"
            src={`/api/videos/${card.id}/preview`}
            alt=""
            aria-hidden="true"
            onLoad={() => setLoaded(true)}
            className={`absolute inset-0 h-full w-full object-cover transition-opacity duration-300 ${loaded ? "opacity-100" : "opacity-0"}`}
          />
        )}
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-transparent to-background/40" />
        {card.people?.length ? (
          <div className="absolute bottom-2 left-2"><FaceDots people={card.people} /></div>
        ) : null}
        {dur && (
          <span className="text-meta absolute bottom-2 right-2 rounded-md bg-background/70 px-1.5 py-0.5 text-foreground">
            {dur}
          </span>
        )}
        {card.status !== "ready" && (
          <span className="absolute left-2 top-2"><StatusChip status={card.status} /></span>
        )}
      </div>
      <div className="mt-2.5">
        <div className="truncate text-base font-medium">{card.filename}</div>
        {size && <div className="text-meta mt-0.5">{size}</div>}
      </div>
    </Link>
  );
}
```

- [ ] **Step 4: Run the VideoCard tests — pass.** `cd frontend && npx vitest run src/components/__tests__/VideoCard.test.tsx` → all pass (the existing card tests + the new hover test).

- [ ] **Step 5: Typecheck + full suite.** `cd frontend && npx tsc -b && npx vitest run` → typecheck clean; ALL tests pass (report count). No other component should break (VideoCard's public props are unchanged).

- [ ] **Step 6: Commit.**
```bash
git add frontend/src/components/VideoCard.tsx frontend/src/components/__tests__/VideoCard.test.tsx
git commit -m "feat(ui): VideoCard hover-preview overlay"
```

---

### Task 7: Final gate

- [ ] **Step 1: Build the SPA.** `cd frontend && npm run build` → succeeds.

- [ ] **Step 2: Full DoD.** `make phase0` → `PHASE 0 DoD: all gates green` (test-backend, test-frontend, test-e2e, docker-smoke, egress). The preview endpoint is ffmpeg+ORM only, so the ml-free docker-smoke/egress gates stay green.

- [ ] **Step 3: Manual smoke (optional but recommended).** With the app running and a processed library, hover a card for ~0.5s → a looping preview fades in; move away → it reverts to the thumbnail; re-hover → instant (cached). Toggle OS reduced-motion → hovering shows no preview.

---

## Notes for the implementer
- **Dependency change:** `pillow` moves from the ML extras to the base `dependencies` (Task 2 Step 1) so the ml-free API/image can encode WebP. It's already installed in the dev venv; the change just makes it a declared base dep (and gets it into the Docker base-deps install). The ml-free boot gate is unaffected — it guards against sklearn/onnxruntime/cv2, not PIL.
- **Animated-webp:** Task 2's test asserts an `ANIM` chunk. Pillow emits animated WebP when given `save_all=True` + `append_images=[...]` (verified working: a 4-frame save produces RIFF/WEBP with `ANIM`). The `features.check("webp_anim")` probe is unreliable on Pillow 12 (returns False even though saving works) — trust the actual save, which the test exercises.
- **Preview frames must exist** for a preview to generate — videos processed before Task 4 have 15 frames (still works, slightly choppier); brand-new/unprocessed videos return 404 "not ready" and the card simply keeps its thumbnail. This is intended.
- **Don't touch** the generic `/api/artifacts/{kind}/{sha}` route or add a DB migration — the preview cache is a derived file keyed by `content_hash`.
- The dedup `_locks` defaultdict grows by one lock per distinct hashed video ever previewed — negligible for a local library; don't add eviction unless it ever matters.
