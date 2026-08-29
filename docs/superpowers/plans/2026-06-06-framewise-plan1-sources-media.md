# Framewise — Plan 1: Sources + Media Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn registered source folders into indexed `videos` with metadata, thumbnails, and sampled frames — the data the faces pipeline (Plan 2) and the UI (Plans 4–5) consume.

**Architecture:** Two new backend modules — `sources` (validate/register folders, walk the tree, content-hash identity, rescan/tombstone) and `media` (ffprobe metadata, thumbnail + preview/detection frame extraction via FFmpeg, content-addressed artifacts) — plus four worker job handlers wiring them into the existing pipeline (`SCAN_SOURCE → PROBE → THUMBNAIL → SAMPLE_FRAMES → ready`) and a `/api/sources` router. Everything builds on Plan 0's frozen contracts (models, queue, worker registry, `is_browser_playable`, `content_hash`/`sha256_file`, `resolve_under_roots`, `artifact_path`, the typed envelope).

**Tech Stack:** Python 3.12, FFmpeg/FFprobe 8.x (on host + already in the Docker image), SQLAlchemy 2.x, FastAPI, pytest. No new pip deps.

**Prerequisites:** Plan 0 is merged to `master` and green (`make phase0`). `ffprobe`/`ffmpeg` are on PATH (verified 8.1.1). Work from repo root `/Users/sauravkoli/Documents/GitHub/temp-vid-player-ml`; activate the venv with `cd backend && . .venv/bin/activate`.

**Contract decisions carried from the Plan-0 handoff:**
- Use `framewise.contracts.identity.sha256_file` / a bytes-sha helper for all artifact names (content-addressed `{sha}.jpg`). Do NOT reimplement hashing.
- Use `framewise.contracts.playable.is_browser_playable` to set `videos.playable`. Do NOT reimplement.
- Video identity = `framewise.contracts.content_hash` (xxhash64 over the file). `size+mtime` is a fast-path skip heuristic only.
- Source roots are **boot-time-immutable** (`Settings.source_roots`). `add_source` is a **sub-path validator** — it may only register a directory that resolves inside an allowlisted root; it never widens the allowlist.
- In Plan 1, `SAMPLE_FRAMES` is the terminal stage → it sets `video.status = ready`. Plan 2 will change `SAMPLE_FRAMES` to enqueue `DETECT_FACES` and move `ready` to after clustering. (Documented so Plan 2 knows to change it.)
- Worker handlers do their DB writes via a `Session` bound to the handler's connection (`Session(bind=ctx["conn"])`). Bulk-write routing through `DBWriter` is a Plan-2 concern (face batches); Plan 1's per-video writes are small.

---

## File Structure (created/modified by this plan)

```
backend/framewise/
  sources/
    __init__.py
    walk.py            # VIDEO_EXTENSIONS, discover_videos(root) -> Iterator[Path]
    service.py         # validate_sub_path, add_source, list_sources
    rescan.py          # upsert_video, tombstone_missing
  media/
    __init__.py
    probe.py           # MediaMeta dataclass, probe(path) -> MediaMeta
    artifacts.py       # save_image_bytes(data_dir, kind, raw) -> sha
    thumbnail.py       # make_thumbnail(path, ts, data_dir) -> sha
    frames.py          # sample_preview_frames(...), sample_detection_frames(...)
    handlers.py        # registers SCAN_SOURCE / PROBE / THUMBNAIL / SAMPLE_FRAMES
  api/routers/sources.py   # GET/POST /api/sources, POST /api/sources/{id}/scan
  worker/__main__.py       # import framewise.media.handlers (registers handlers)
  api/app.py               # include sources router
backend/tests/
  conftest.py          # add `video_clip` fixture (ffmpeg lavfi), `data_dir` fixture
  test_sources_walk.py  test_media_probe.py  test_media_artifacts.py
  test_media_thumbnail.py  test_media_frames.py  test_sources_service.py
  test_rescan.py  test_media_handlers.py  test_sources_api.py
  test_pipeline_integration.py
```

---

## Task 1: Test fixtures — generate real clips with FFmpeg

**Files:**
- Modify: `backend/tests/conftest.py`

- [ ] **Step 1: Add fixtures to `backend/tests/conftest.py`** (append; keep the existing `tmp_db_url`)

```python
import shutil
import subprocess
from pathlib import Path
import pytest


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        pytest.skip("ffmpeg not on PATH")
    return exe


@pytest.fixture()
def data_dir(tmp_path) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    return d


@pytest.fixture()
def video_clip(tmp_path):
    """Factory: make a small real H.264/AAC mp4 with the given name/seconds."""
    def _make(name: str = "clip.mp4", seconds: int = 2) -> Path:
        out = tmp_path / name
        subprocess.run([
            _ffmpeg(), "-y", "-f", "lavfi", "-i",
            f"testsrc=duration={seconds}:size=320x240:rate=10",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-shortest", str(out),
        ], check=True, capture_output=True)
        return out
    return _make
```

- [ ] **Step 2: Sanity-run** — there is nothing to test yet; just confirm the fixture imports cleanly:

Run: `cd backend && . .venv/bin/activate && python -c "import tests.conftest"`
Expected: no error.

- [ ] **Step 3: Commit**

```bash
git add backend/tests/conftest.py
git commit -m "test(plan1): ffmpeg-backed video_clip + data_dir fixtures"
```

---

## Task 2: Video discovery (`sources/walk.py`)

**Files:**
- Create: `backend/framewise/sources/__init__.py` (empty), `backend/framewise/sources/walk.py`
- Create: `backend/tests/test_sources_walk.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_sources_walk.py`

```python
from framewise.sources.walk import discover_videos, VIDEO_EXTENSIONS


def test_discovers_only_video_files_recursively(tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.MKV").write_bytes(b"x")   # case-insensitive
    (tmp_path / "notes.txt").write_bytes(b"x")
    (tmp_path / "image.jpg").write_bytes(b"x")
    found = sorted(p.name for p in discover_videos(tmp_path))
    assert found == ["a.mp4", "b.MKV"]


def test_extension_set_includes_common_containers():
    for ext in (".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"):
        assert ext in VIDEO_EXTENSIONS
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_sources_walk.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement** — `backend/framewise/sources/__init__.py` empty; `backend/framewise/sources/walk.py`:

```python
from collections.abc import Iterator
from pathlib import Path

VIDEO_EXTENSIONS = {
    ".mp4", ".m4v", ".mkv", ".mov", ".webm", ".avi", ".wmv",
    ".flv", ".mpg", ".mpeg", ".ts", ".3gp",
}


def discover_videos(root: Path) -> Iterator[Path]:
    """Yield every video file under root (recursive), matched by extension
    case-insensitively. Symlinks are not followed (Path.rglob does not follow
    directory symlinks by default on CPython)."""
    for path in Path(root).rglob("*"):
        if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS:
            yield path
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_sources_walk.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/sources backend/tests/test_sources_walk.py
git commit -m "feat(sources): recursive video discovery by extension"
```

---

## Task 3: FFprobe metadata (`media/probe.py`)

**Files:**
- Create: `backend/framewise/media/__init__.py` (empty), `backend/framewise/media/probe.py`
- Create: `backend/tests/test_media_probe.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_media_probe.py`

```python
from framewise.media.probe import probe, MediaMeta


def test_probe_reads_real_clip(video_clip):
    p = video_clip("probe.mp4", seconds=2)
    meta = probe(p)
    assert isinstance(meta, MediaMeta)
    assert meta.width == 320 and meta.height == 240
    assert meta.video_codec == "h264"
    assert meta.audio_codec == "aac"
    assert 1.5 <= meta.duration <= 2.6
    assert meta.size > 0
    assert meta.fps and 9 <= meta.fps <= 11
    assert "mp4" in (meta.container or "")
    assert meta.playable is True          # h264/aac/mp4
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_media_probe.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement** — `backend/framewise/media/__init__.py` empty; `backend/framewise/media/probe.py`:

```python
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from framewise.contracts.playable import is_browser_playable


@dataclass
class MediaMeta:
    container: str | None
    video_codec: str | None
    audio_codec: str | None
    duration: float | None
    width: int | None
    height: int | None
    fps: float | None
    size: int | None
    playable: bool


def _ffprobe() -> str:
    exe = shutil.which("ffprobe")
    if exe is None:
        raise RuntimeError("ffprobe not found on PATH")
    return exe


def _parse_fps(rate: str | None) -> float | None:
    if not rate or "/" not in rate:
        return None
    num, den = rate.split("/", 1)
    try:
        den_f = float(den)
        return round(float(num) / den_f, 3) if den_f else None
    except ValueError:
        return None


def probe(path: Path) -> MediaMeta:
    out = subprocess.run(
        [_ffprobe(), "-v", "quiet", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        check=True, capture_output=True, text=True, timeout=60,
    )
    data = json.loads(out.stdout)
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    a = next((s for s in streams if s.get("codec_type") == "audio"), {})

    container = fmt.get("format_name")
    vcodec = v.get("codec_name")
    acodec = a.get("codec_name")
    duration = float(fmt["duration"]) if fmt.get("duration") else None
    width = int(v["width"]) if v.get("width") else None
    height = int(v["height"]) if v.get("height") else None
    fps = _parse_fps(v.get("r_frame_rate"))
    size = int(fmt["size"]) if fmt.get("size") else None

    return MediaMeta(
        container=container, video_codec=vcodec, audio_codec=acodec,
        duration=duration, width=width, height=height, fps=fps, size=size,
        playable=is_browser_playable(container, vcodec, acodec),
    )
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_media_probe.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/media backend/tests/test_media_probe.py
git commit -m "feat(media): ffprobe metadata + playable derivation"
```

---

## Task 4: Content-addressed image artifacts (`media/artifacts.py`)

**Files:**
- Create: `backend/framewise/media/artifacts.py`
- Create: `backend/tests/test_media_artifacts.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_media_artifacts.py`

```python
import hashlib
from framewise.media.artifacts import save_image_bytes
from framewise.contracts.paths import ArtifactKind, artifact_path


def test_saves_content_addressed_and_is_idempotent(data_dir):
    raw = b"\xff\xd8\xff fake-jpeg-bytes"
    sha = save_image_bytes(data_dir, ArtifactKind.THUMB, raw)
    assert sha == hashlib.sha256(raw).hexdigest()
    dest = artifact_path(data_dir, ArtifactKind.THUMB, sha)
    assert dest.exists() and dest.read_bytes() == raw
    # second save is a no-op write but returns the same sha
    assert save_image_bytes(data_dir, ArtifactKind.THUMB, raw) == sha
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_media_artifacts.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/media/artifacts.py`:

```python
import hashlib
from pathlib import Path

from framewise.contracts.paths import ArtifactKind, artifact_path


def save_image_bytes(data_dir: Path, kind: ArtifactKind, raw: bytes) -> str:
    """Content-address `raw` by sha256, write it under data_dir/<kind>/<sha>.jpg
    (idempotent), and return the sha. The dir is created if missing."""
    sha = hashlib.sha256(raw).hexdigest()
    dest = artifact_path(data_dir, kind, sha)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        tmp = dest.with_suffix(".jpg.tmp")
        tmp.write_bytes(raw)
        tmp.replace(dest)          # atomic
    return sha
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_media_artifacts.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/media/artifacts.py backend/tests/test_media_artifacts.py
git commit -m "feat(media): content-addressed image artifact writer"
```

---

## Task 5: Thumbnail extraction (`media/thumbnail.py`)

**Files:**
- Create: `backend/framewise/media/thumbnail.py`
- Create: `backend/tests/test_media_thumbnail.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_media_thumbnail.py`

```python
from framewise.media.thumbnail import make_thumbnail
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.contracts.paths import is_valid_sha


def test_make_thumbnail_produces_a_jpeg_artifact(video_clip, data_dir):
    clip = video_clip("thumb.mp4", seconds=2)
    sha = make_thumbnail(clip, ts=1.0, data_dir=data_dir)
    assert is_valid_sha(sha)
    dest = artifact_path(data_dir, ArtifactKind.THUMB, sha)
    assert dest.exists()
    # JPEG magic bytes
    assert dest.read_bytes()[:2] == b"\xff\xd8"
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_media_thumbnail.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/media/thumbnail.py`:

```python
import shutil
import subprocess
from pathlib import Path

from framewise.contracts.paths import ArtifactKind
from framewise.media.artifacts import save_image_bytes


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise RuntimeError("ffmpeg not found on PATH")
    return exe


def make_thumbnail(path: Path, ts: float, data_dir: Path,
                   width: int = 640) -> str:
    """Extract one frame at `ts` seconds, scaled to `width` (keeping aspect),
    as JPEG; store content-addressed and return its sha."""
    out = subprocess.run(
        [_ffmpeg(), "-nostdin", "-y", "-ss", str(ts), "-i", str(path),
         "-frames:v", "1", "-vf", f"scale={width}:-2",
         "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
        check=True, capture_output=True, timeout=60,
    )
    return save_image_bytes(data_dir, ArtifactKind.THUMB, out.stdout)
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_media_thumbnail.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/media/thumbnail.py backend/tests/test_media_thumbnail.py
git commit -m "feat(media): single-frame thumbnail extraction"
```

---

## Task 6: Preview + detection frame sampling (`media/frames.py`)

**Files:**
- Create: `backend/framewise/media/frames.py`
- Create: `backend/tests/test_media_frames.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_media_frames.py`

```python
from framewise.media.frames import sample_preview_frames, sample_detection_frames
from framewise.contracts.paths import is_valid_sha


def test_preview_frames_are_evenly_spaced(video_clip, data_dir):
    clip = video_clip("prev.mp4", seconds=4)
    frames = sample_preview_frames(clip, duration=4.0, n=5, data_dir=data_dir)
    assert len(frames) == 5
    ts = [t for t, _ in frames]
    assert ts == sorted(ts)
    assert all(0 <= t <= 4 for t in ts)
    assert all(is_valid_sha(sha) for _, sha in frames)


def test_detection_frames_capped_and_valid(video_clip, data_dir):
    clip = video_clip("det.mp4", seconds=4)
    frames = sample_detection_frames(clip, duration=4.0, fps_cap=0.5,
                                     data_dir=data_dir, max_frames=50)
    # ~0.5 fps over 4s => up to ~2-8 frames depending on scene cuts; never 0, never huge
    assert 1 <= len(frames) <= 50
    assert all(is_valid_sha(sha) for _, sha in frames)
    assert [t for t, _ in frames] == sorted(t for t, _ in frames)
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_media_frames.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/media/frames.py`:

```python
import shutil
import subprocess
from pathlib import Path

from framewise.contracts.paths import ArtifactKind
from framewise.media.artifacts import save_image_bytes


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise RuntimeError("ffmpeg not found on PATH")
    return exe


def _grab(path: Path, ts: float, width: int) -> bytes:
    out = subprocess.run(
        [_ffmpeg(), "-nostdin", "-y", "-ss", str(ts), "-i", str(path),
         "-frames:v", "1", "-vf", f"scale={width}:-2",
         "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
        check=True, capture_output=True, timeout=60,
    )
    return out.stdout


def sample_preview_frames(path: Path, duration: float, n: int,
                          data_dir: Path, width: int = 320) -> list[tuple[float, str]]:
    """n low-res frames at even timestamps (UI hover-scrub only)."""
    if duration <= 0 or n <= 0:
        return []
    out: list[tuple[float, str]] = []
    for i in range(n):
        ts = round(duration * (i + 0.5) / n, 3)
        sha = save_image_bytes(data_dir, ArtifactKind.PREVIEW, _grab(path, ts, width))
        out.append((ts, sha))
    return out


def sample_detection_frames(path: Path, duration: float, data_dir: Path,
                            fps_cap: float = 0.5, max_frames: int = 600,
                            width: int = 1280) -> list[tuple[float, str]]:
    """Frames for face detection: even time sampling at `fps_cap` (1 frame /
    (1/fps_cap) seconds), capped at max_frames, at ~720p+ width. (Plan 2 may add
    scene-aware selection; even sampling is the robust, deterministic baseline.)"""
    if duration <= 0:
        return []
    step = 1.0 / fps_cap if fps_cap > 0 else duration
    count = min(max_frames, max(1, int(duration // step) + 1))
    out: list[tuple[float, str]] = []
    for i in range(count):
        ts = round(min(i * step + step / 2, max(duration - 0.001, 0)), 3)
        sha = save_image_bytes(data_dir, ArtifactKind.DETECTION, _grab(path, ts, width))
        out.append((ts, sha))
    return out
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_media_frames.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/media/frames.py backend/tests/test_media_frames.py
git commit -m "feat(media): preview + detection frame sampling"
```

---

## Task 7: Source service — validate + register (`sources/service.py`)

**Files:**
- Create: `backend/framewise/sources/service.py`
- Create: `backend/tests/test_sources_service.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_sources_service.py`

```python
import pytest
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source
from framewise.sources.service import add_source, list_sources, SourceError


def _session(tmp_db_url):
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_add_source_inside_root_succeeds(tmp_db_url, tmp_path):
    root = tmp_path / "media"; root.mkdir()
    sub = root / "movies"; sub.mkdir()
    Session = _session(tmp_db_url)
    with Session() as s:
        src = add_source(s, str(sub), label="Movies", roots=[root])
        s.commit()
        assert src.root_path == str(sub.resolve())
        assert [x.label for x in list_sources(s)] == ["Movies"]


def test_add_source_outside_roots_rejected(tmp_db_url, tmp_path):
    root = tmp_path / "media"; root.mkdir()
    outside = tmp_path / "secret"; outside.mkdir()
    Session = _session(tmp_db_url)
    with Session() as s:
        with pytest.raises(SourceError):
            add_source(s, str(outside), label="Nope", roots=[root])


def test_add_source_nonexistent_dir_rejected(tmp_db_url, tmp_path):
    root = tmp_path / "media"; root.mkdir()
    Session = _session(tmp_db_url)
    with Session() as s:
        with pytest.raises(SourceError):
            add_source(s, str(root / "ghost"), label="Ghost", roots=[root])
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_sources_service.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/sources/service.py`:

```python
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.db.models import Source


class SourceError(Exception):
    pass


def _validate_sub_path(sub_path: str, roots: list[Path]) -> Path:
    """A source must be an existing directory whose realpath is inside an
    allowlisted boot-time root. Returns the resolved path or raises."""
    if not roots:
        raise SourceError("no source roots configured")
    real = Path(sub_path).resolve()
    if not real.is_dir():
        raise SourceError("not a directory")
    for root in roots:
        rroot = root.resolve()
        if real == rroot or rroot in real.parents:
            return real
    raise SourceError("path is outside the allowlisted source roots")


def add_source(session: Session, sub_path: str, label: str,
               roots: list[Path], type: str = "local") -> Source:
    real = _validate_sub_path(sub_path, roots)
    src = Source(label=label, root_path=str(real), type=type)
    session.add(src)
    session.flush()
    return src


def list_sources(session: Session) -> list[Source]:
    return list(session.scalars(select(Source).order_by(Source.id)))
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_sources_service.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/sources/service.py backend/tests/test_sources_service.py
git commit -m "feat(sources): add_source sub-path validator + list_sources"
```

---

## Task 8: Rescan — upsert by content hash + tombstone (`sources/rescan.py`)

**Files:**
- Create: `backend/framewise/sources/rescan.py`
- Create: `backend/tests/test_rescan.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_rescan.py`

```python
from pathlib import Path
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video
from framewise.sources.rescan import upsert_video, tombstone_missing


def _session(tmp_db_url):
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_upsert_inserts_then_dedupes_by_hash(tmp_db_url, tmp_path):
    f = tmp_path / "a.mp4"; f.write_bytes(b"video-bytes" * 100)
    Session = _session(tmp_db_url)
    with Session() as s:
        src = Source(label="x", root_path=str(tmp_path)); s.add(src); s.flush()
        v1, created1 = upsert_video(s, src.id, f)
        assert created1 is True and v1.status == "pending"
        v2, created2 = upsert_video(s, src.id, f)   # same content -> same row
        assert created2 is False and v2.id == v1.id


def test_upsert_detects_move_updates_path(tmp_db_url, tmp_path):
    f = tmp_path / "a.mp4"; f.write_bytes(b"same-content" * 100)
    Session = _session(tmp_db_url)
    with Session() as s:
        src = Source(label="x", root_path=str(tmp_path)); s.add(src); s.flush()
        v1, _ = upsert_video(s, src.id, f)
        moved = tmp_path / "renamed.mp4"; f.rename(moved)
        v2, created = upsert_video(s, src.id, moved)
        assert created is False and v2.id == v1.id
        assert v2.abs_path == str(moved) and v2.filename == "renamed.mp4"


def test_tombstone_marks_videos_whose_files_are_gone(tmp_db_url, tmp_path):
    f = tmp_path / "a.mp4"; f.write_bytes(b"bytes" * 100)
    Session = _session(tmp_db_url)
    with Session() as s:
        src = Source(label="x", root_path=str(tmp_path)); s.add(src); s.flush()
        v, _ = upsert_video(s, src.id, f); s.flush()
        seen_hashes = {v.content_hash}
        n = tombstone_missing(s, src.id, seen_hashes)
        assert n == 0 and v.deleted is False           # still present
        n2 = tombstone_missing(s, src.id, set())        # nothing seen -> gone
        assert n2 == 1
        got = s.scalar(select(Video).where(Video.id == v.id))
        assert got.deleted is True
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_rescan.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/sources/rescan.py`:

```python
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from framewise.contracts.identity import content_hash
from framewise.db.models import Video


def upsert_video(session: Session, source_id: int, path: Path) -> tuple[Video, bool]:
    """Insert a new pending Video for `path`, or — if a video with the same
    content hash already exists — update its abs_path/filename (handles moves)
    and un-tombstone it. Returns (video, created)."""
    chash = content_hash(path)
    existing = session.scalar(select(Video).where(Video.content_hash == chash))
    if existing is not None:
        existing.abs_path = str(path)
        existing.filename = path.name
        existing.deleted = False
        session.flush()
        return existing, False
    v = Video(source_id=source_id, abs_path=str(path), content_hash=chash,
              filename=path.name, status="pending")
    session.add(v)
    session.flush()
    return v, True


def tombstone_missing(session: Session, source_id: int,
                      seen_hashes: set[str]) -> int:
    """Mark deleted=True for non-deleted videos of this source whose content
    hash was NOT seen in the latest walk. Returns the number tombstoned."""
    rows = session.scalars(
        select(Video).where(Video.source_id == source_id, Video.deleted == False)  # noqa: E712
    ).all()
    n = 0
    for v in rows:
        if v.content_hash not in seen_hashes:
            v.deleted = True
            n += 1
    session.flush()
    return n
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_rescan.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/sources/rescan.py backend/tests/test_rescan.py
git commit -m "feat(sources): content-hash upsert + move detection + tombstone"
```

---

## Task 9: Pipeline job handlers (`media/handlers.py`)

**Files:**
- Create: `backend/framewise/media/handlers.py`
- Modify: `backend/framewise/worker/__main__.py` (import media handlers)
- Create: `backend/tests/test_media_handlers.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_media_handlers.py`

```python
import json
from sqlalchemy import select, text
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, PreviewFrame, DetectionFrame
from framewise.contracts.enums import JobType, VideoStatus
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
import framewise.media.handlers  # noqa: F401  (registers handlers)


def _drain(engine, worker_id="w1", limit=200):
    with engine.connect() as conn:
        for _ in range(limit):
            if not run_once(conn, worker_id):
                break


def test_full_pipeline_makes_a_video_ready(tmp_path, video_clip, monkeypatch):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}")
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)

    # one real clip in a source dir
    srcdir = tmp_path / "media"; srcdir.mkdir()
    clip = video_clip("a.mp4", seconds=3)
    clip.rename(srcdir / "a.mp4")

    with Session() as s:
        src = Source(label="m", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()

    # run the worker until idle (SCAN -> PROBE -> THUMBNAIL -> SAMPLE_FRAMES)
    import framewise.media.handlers as H
    monkeypatch.setattr(H, "DATA_DIR", tmp_path / "data")
    _drain(eng)

    with Session() as s:
        v = s.scalar(select(Video))
        assert v is not None
        assert v.status == VideoStatus.READY.value
        assert v.video_codec == "h264" and v.playable is True
        assert v.thumbnail_sha is not None
        assert s.scalar(select(PreviewFrame)) is not None
        assert s.scalar(select(DetectionFrame)) is not None
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_media_handlers.py -v`
Expected: FAIL (`ModuleNotFoundError: framewise.media.handlers`).

- [ ] **Step 3: Implement** — `backend/framewise/media/handlers.py`:

```python
"""Media-pipeline job handlers: SCAN_SOURCE -> PROBE -> THUMBNAIL ->
SAMPLE_FRAMES -> ready. Registered on import (the worker entrypoint imports
this module). DB writes go through a Session bound to the handler's connection.

DATA_DIR is read from settings at import; tests monkeypatch it.
"""
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.config import get_settings
from framewise.contracts.enums import JobType, VideoStatus
from framewise.db.models import DetectionFrame, PreviewFrame, Source, Video
from framewise.jobs import queue as q
from framewise.media import frames as frames_mod
from framewise.media import probe as probe_mod
from framewise.media import thumbnail as thumb_mod
from framewise.sources.rescan import tombstone_missing, upsert_video
from framewise.sources.walk import discover_videos
from framewise.worker.registry import register

DATA_DIR = get_settings().data_dir


def _video(session: Session, video_id: int) -> Video:
    v = session.scalar(select(Video).where(Video.id == video_id))
    if v is None:
        raise RuntimeError(f"video {video_id} not found")
    return v


@register(JobType.SCAN_SOURCE)
def scan_source(payload, ctx):
    with Session(bind=ctx["conn"]) as s:
        src = s.scalar(select(Source).where(Source.id == payload["source_id"]))
        if src is None:
            raise RuntimeError("source not found")
        seen: set[str] = set()
        for path in discover_videos(Path(src.root_path)):
            v, _ = upsert_video(s, src.id, path)
            seen.add(v.content_hash)
            q.enqueue(s, JobType.PROBE, {"video_id": v.id}, priority=10)
        tombstone_missing(s, src.id, seen)
        src.last_scanned_at = datetime.now(timezone.utc)
        s.commit()


@register(JobType.PROBE)
def probe_video(payload, ctx):
    with Session(bind=ctx["conn"]) as s:
        v = _video(s, payload["video_id"])
        v.status = VideoStatus.PROBING.value
        meta = probe_mod.probe(Path(v.abs_path))
        v.container, v.video_codec, v.audio_codec = meta.container, meta.video_codec, meta.audio_codec
        v.duration, v.width, v.height, v.fps = meta.duration, meta.width, meta.height, meta.fps
        v.size, v.playable = meta.size, meta.playable
        v.status = VideoStatus.THUMBNAILING.value
        q.enqueue(s, JobType.THUMBNAIL, {"video_id": v.id}, priority=20)
        s.commit()


@register(JobType.THUMBNAIL)
def thumbnail_video(payload, ctx):
    with Session(bind=ctx["conn"]) as s:
        v = _video(s, payload["video_id"])
        ts = (v.duration or 2.0) / 2.0
        v.thumbnail_sha = thumb_mod.make_thumbnail(Path(v.abs_path), ts, DATA_DIR)
        v.status = VideoStatus.SAMPLING.value
        q.enqueue(s, JobType.SAMPLE_FRAMES, {"video_id": v.id}, priority=30)
        s.commit()


@register(JobType.SAMPLE_FRAMES)
def sample_frames_video(payload, ctx):
    with Session(bind=ctx["conn"]) as s:
        v = _video(s, payload["video_id"])
        dur = v.duration or 2.0
        for ts, sha in frames_mod.sample_preview_frames(Path(v.abs_path), dur, 15, DATA_DIR):
            s.add(PreviewFrame(video_id=v.id, ts_seconds=ts, image_sha=sha))
        for ts, sha in frames_mod.sample_detection_frames(Path(v.abs_path), dur, DATA_DIR):
            s.add(DetectionFrame(video_id=v.id, ts_seconds=ts, image_sha=sha))
        # Plan 1 terminal stage. Plan 2 changes this to enqueue DETECT_FACES.
        v.status = VideoStatus.READY.value
        s.commit()
```

- [ ] **Step 4: Wire handlers into the worker entrypoint** — modify `backend/framewise/worker/__main__.py`, adding the media handlers import next to the existing one:

```python
from framewise.worker import handlers  # noqa: F401 (registers NOOP handler)
from framewise.media import handlers as media_handlers  # noqa: F401 (registers media pipeline)
```

- [ ] **Step 5: Run to verify pass**

Run: `pytest tests/test_media_handlers.py -v`
Expected: PASS. If the integration test's `DATA_DIR` monkeypatch is awkward, the handler reads module-level `DATA_DIR`; the test sets `H.DATA_DIR` — confirm thumbnails/frames land under `tmp_path/data`.

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/media/handlers.py backend/framewise/worker/__main__.py backend/tests/test_media_handlers.py
git commit -m "feat(media): SCAN/PROBE/THUMBNAIL/SAMPLE_FRAMES pipeline handlers"
```

---

## Task 10: Sources API router

**Files:**
- Create: `backend/framewise/api/routers/sources.py`
- Modify: `backend/framewise/api/app.py` (include router)
- Create: `backend/tests/test_sources_api.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_sources_api.py`

```python
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base


def _client(monkeypatch, tmp_path):
    root = tmp_path / "media"; (root / "movies").mkdir(parents=True)
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(root))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    Base.metadata.create_all(get_engine())
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), root


def test_add_and_list_sources(monkeypatch, tmp_path):
    client, root = _client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/sources",
                        json={"sub_path": str(root / "movies"), "label": "Movies"},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 200 and r.json()["data"]["label"] == "Movies"
        lst = client.get("/api/sources").json()["data"]["items"]
        assert len(lst) == 1 and lst[0]["label"] == "Movies"
    finally:
        get_engine.cache_clear()


def test_add_source_outside_root_is_400(monkeypatch, tmp_path):
    client, root = _client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/sources",
                        json={"sub_path": str(tmp_path / "elsewhere"), "label": "x"},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 400 and r.json()["ok"] is False
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_sources_api.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/api/routers/sources.py`:

```python
from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from framewise.api.deps import get_engine
from framewise.config import get_settings
from framewise.contracts.enums import JobType
from framewise.contracts.envelope import error, ok
from framewise.db.session import make_session_factory
from framewise.jobs import queue as q
from framewise.sources.service import SourceError, add_source, list_sources

router = APIRouter()


class SourceOut(BaseModel):
    id: int
    label: str
    root_path: str
    type: str
    status: str


class SourceEnvelope(BaseModel):
    ok: bool
    data: SourceOut


class SourceListData(BaseModel):
    items: list[SourceOut]


class SourceListEnvelope(BaseModel):
    ok: bool
    data: SourceListData


def _out(src) -> dict:
    return {"id": src.id, "label": src.label, "root_path": src.root_path,
            "type": src.type, "status": src.status}


@router.get("/sources", response_model=SourceListEnvelope)
def get_sources():
    Session = make_session_factory(get_engine())
    with Session() as s:
        return ok({"items": [_out(x) for x in list_sources(s)]})


@router.post("/sources", response_model=SourceEnvelope,
             responses={400: {"description": "Invalid source path"}})
def post_source(sub_path: str = Body(..., embed=True),
                label: str = Body(..., embed=True)):
    roots = get_settings().source_roots
    Session = make_session_factory(get_engine())
    with Session() as s:
        try:
            src = add_source(s, sub_path, label, roots=roots)
            s.commit()
            return ok(_out(src))
        except SourceError as exc:
            return JSONResponse(error("invalid_source", str(exc)), status_code=400)


@router.post("/sources/{source_id}/scan")
def scan(source_id: int):
    Session = make_session_factory(get_engine())
    with Session() as s:
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": source_id}, priority=5)
        s.commit()
    return ok({"queued": True})
```

- [ ] **Step 4: Include the router** — modify `backend/framewise/api/app.py`, after the jobs router include:

```python
    from framewise.api.routers import sources as sources_router
    app.include_router(sources_router.router, prefix="/api")
```

- [ ] **Step 5: Run to verify pass**

Run: `pytest tests/test_sources_api.py -v`
Expected: PASS.

- [ ] **Step 6: Regenerate the contract + FE types, then commit**

```bash
cd backend && . .venv/bin/activate && python scripts/export_openapi.py
cd ../frontend && npx openapi-typescript ../openapi.json -o src/lib/api/types.ts && npx tsc --noEmit
cd ..
git add backend/framewise/api/routers/sources.py backend/framewise/api/app.py backend/tests/test_sources_api.py openapi.json frontend/src/lib/api/types.ts
git commit -m "feat(api): /api/sources (add sub-path-validated, list, scan)"
```

---

## Task 11: End-to-end integration test (scan a folder → ready videos)

**Files:**
- Create: `backend/tests/test_pipeline_integration.py`

- [ ] **Step 1: Write the test** — `backend/tests/test_pipeline_integration.py`

```python
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, PreviewFrame, DetectionFrame
from framewise.contracts.enums import JobType, VideoStatus
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
import framewise.media.handlers as H


def test_two_clip_folder_indexes_to_ready(tmp_path, video_clip, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setattr(H, "DATA_DIR", data)
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}")
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)

    srcdir = tmp_path / "lib"; srcdir.mkdir()
    for name in ("one.mp4", "two.mp4"):
        clip = video_clip(name, seconds=2)
        clip.rename(srcdir / name)

    with Session() as s:
        src = Source(label="lib", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()

    with eng.connect() as conn:
        for _ in range(500):
            if not run_once(conn, "w1"):
                break

    with Session() as s:
        vids = list(s.scalars(select(Video)))
        assert len(vids) == 2
        assert all(v.status == VideoStatus.READY.value for v in vids)
        assert all(v.thumbnail_sha and v.duration and v.video_codec == "h264" for v in vids)
        assert s.scalar(select(func.count()).select_from(PreviewFrame)) >= 2
        assert s.scalar(select(func.count()).select_from(DetectionFrame)) >= 2
        # no failed jobs
        from framewise.db.models import Job
        failed = s.scalar(select(func.count()).select_from(Job).where(Job.status == "failed"))
        assert failed == 0
```

- [ ] **Step 2: Run to verify pass**

Run: `pytest tests/test_pipeline_integration.py -v`
Expected: PASS.

- [ ] **Step 3: Run the FULL suite to confirm no regressions**

Run: `cd backend && . .venv/bin/activate && pytest -q`
Expected: all green (Plan 0's 65 + Plan 1's new tests).

- [ ] **Step 4: Commit**

```bash
git add backend/tests/test_pipeline_integration.py
git commit -m "test(media): end-to-end folder scan -> ready videos integration"
```

---

## Task 12: Update the handoff doc

**Files:**
- Modify: `docs/superpowers/plans/phase-0-handoff.md` (mark Agent A items done)

- [ ] **Step 1:** Under "Agent A — sources + media", note that Plan 1 delivered discovery, ffprobe metadata, thumbnails, preview+detection frames, content-hash rescan/tombstone, and the `/api/sources` API; and that `SAMPLE_FRAMES` currently sets `status=ready` (Plan 2 must change it to enqueue `DETECT_FACES`).

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/plans/phase-0-handoff.md
git commit -m "docs: mark Plan 1 (sources+media) delivered in handoff"
```

---

## Self-Review

**Spec coverage (Plan 1 = spec §6 `sources` + `media`, and the SCAN→PROBE→THUMBNAIL→SAMPLE_FRAMES portion of §5):**
- Register/validate source dirs (sub-path validator, env-immutable roots) → Task 7 ✓
- Walk tree → discover videos → Task 2 ✓
- Content-hash identity + move detection + tombstone on rescan → Task 8 ✓
- FFprobe metadata + `is_browser_playable` → Task 3 ✓
- Thumbnail → Task 5 ✓; content-addressed artifacts → Task 4 ✓
- Preview frames (decoupled, low-res) + detection frames (rate-capped, ~720p) → Task 6 ✓
- Pipeline handlers wiring `video.status` through the stages → Task 9 ✓
- `/api/sources` (typed envelopes, sub-path validation) → Task 10 ✓
- End-to-end verification → Task 11 ✓

**Deferred (documented, not silent):** scene-aware detection sampling and the single-pass FFmpeg optimization are noted in Task 6 as a Plan-2 refinement (even-interval sampling is the deterministic baseline). `DETECT_FACES`/`EMBED_FACES` handlers are Plan 2. The `DBWriter` bulk-write path is Plan 2 (Plan 1 writes are small, per-video).

**Placeholder scan:** every code step is complete and runnable; no TBD/TODO. FFmpeg/ffprobe commands are concrete.

**Type consistency:** `MediaMeta` fields match what `probe_video` reads and the `videos` columns; `save_image_bytes(data_dir, kind, raw)`, `make_thumbnail(path, ts, data_dir)`, `sample_preview_frames(path, duration, n, data_dir)`, `sample_detection_frames(path, duration, data_dir, fps_cap, max_frames)`, `upsert_video(session, source_id, path) -> (Video, bool)`, `tombstone_missing(session, source_id, seen_hashes) -> int`, `add_source(session, sub_path, label, roots, type)`, and the `JobType` enum values used in handlers all match across tasks and Plan 0's frozen contracts. The handlers' module-level `DATA_DIR` is the single knob the tests monkeypatch.
