# Sample-Frames Keyframe Extraction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the ~600-process-per-video frame extraction in `sample_detection_frames` with a single keyframe-anchored, hardware-accelerated `ffmpeg` pass per video, cutting both the 44% extraction slice and (via fewer frames) the 39% detection slice, while preserving the `list[(ts, sha)]` output contract.

**Architecture:** A new pure-helper module `framewise/media/keyframes.py` holds the keyframe machinery: a JPEG-marker stream splitter, a `showinfo` timestamp parser, a frame-selection policy (cap-thinning + sparse-keyframe floor fallback), hardware-accel detection, and a single-pass keyframe extractor. `frames.py:sample_detection_frames` is rewritten to orchestrate them: extract all keyframes in one ffmpeg pass → select which to keep → content-address them; for sparse-keyframe/short videos, fall back to even linear sampling. A `benchmarks/` harness validates per-video face counts + within-video cluster counts against the live baseline DB before merge.

**Tech Stack:** Python 3.12, ffmpeg/ffprobe subprocess, numpy, pytest 9.x, SQLAlchemy (callers only). No new third-party dependencies.

---

## File Structure

- `backend/framewise/media/keyframes.py` (new) — keyframe extraction machinery. One responsibility: turn a video path into selected `(timestamp, jpeg_bytes)` pairs via a single keyframe-only ffmpeg pass, plus the pure selection policy. No DB, no content-addressing (caller's job), no import of `frames.py` (avoids a cycle).
- `backend/framewise/media/frames.py` (modify) — `sample_detection_frames` rewritten to orchestrate `keyframes.py`; existing `_grab` / `_extract_frames` / `sample_preview_frames` reused unchanged for the linear-fallback path and previews.
- `backend/tests/test_keyframes.py` (new) — unit + integration tests for `keyframes.py`.
- `backend/tests/test_media_frames.py` (modify) — add integration tests for the new keyframe + linear-fallback behavior; existing tests stay green.
- `benchmarks/validate_keyframe_sampling.py` (new) — baseline-diff validation harness.
- `benchmarks/tests/test_validate_keyframe_sampling.py` (new) — smoke test for the harness.

**Conventions:** backend tests run from `backend/` with the venv active (`pytest -q tests/<file>`). pytest is 9.x — its progress shows `.`/`u` chars and may omit a "N passed" line; **the exit code is authoritative** (`rc=0` = green). Commits are plain (NO co-author / AI-attribution footer). The detection-frame JPEGs are persisted content-addressed and reused by `detect_faces` and `hero.py`, so the `(ts, sha)` output contract and on-disk `ArtifactKind.DETECTION` JPEGs must be preserved.

**Spec:** `docs/superpowers/specs/2026-06-15-sample-frames-keyframe-extraction-design.md`.

---

## Task 1: `keyframes.py` skeleton + JPEG-marker stream splitter

**Files:**
- Create: `backend/framewise/media/keyframes.py`
- Create: `backend/tests/test_keyframes.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_keyframes.py`:
```python
from framewise.media import keyframes as K


def test_split_mjpeg_stream_separates_concatenated_jpegs():
    # Three minimal "JPEGs": each starts FFD8 and ends FFD9, with arbitrary
    # payload bytes in between (including a non-marker 0xFF to prove we don't
    # split on stray 0xFF bytes).
    j1 = b"\xff\xd8" + b"AAA\xff\x00" + b"\xff\xd9"
    j2 = b"\xff\xd8" + b"BBBB" + b"\xff\xd9"
    j3 = b"\xff\xd8" + b"C" + b"\xff\xd9"
    out = K.split_mjpeg_stream(j1 + j2 + j3)
    assert out == [j1, j2, j3]


def test_split_mjpeg_stream_ignores_trailing_partial_frame():
    j1 = b"\xff\xd8" + b"AAA" + b"\xff\xd9"
    partial = b"\xff\xd8" + b"no-eoi-here"
    assert K.split_mjpeg_stream(j1 + partial) == [j1]


def test_split_mjpeg_stream_empty():
    assert K.split_mjpeg_stream(b"") == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && pytest -q tests/test_keyframes.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'framewise.media.keyframes'`.

- [ ] **Step 3: Create `backend/framewise/media/keyframes.py`**

```python
"""Keyframe-anchored detection-frame extraction.

`sample_detection_frames` (in `frames.py`) used to spawn one ffmpeg process per
sampled timestamp (~600/video). This module replaces that with a single
keyframe-only ffmpeg pass per video: decode just the keyframes (`-skip_frame
nokey`), pipe them back as a concatenated MJPEG stream, and pair each JPEG with
its presentation timestamp parsed from the `showinfo` filter. The caller
content-addresses the bytes. Pure helpers (splitting, parsing, selection) carry
no I/O so they unit-test without ffmpeg.

This module must NOT import `frames.py` (frames.py imports this one)."""
import functools
import math
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

# Hardware-decode methods to try, in order, when FRAMEWISE_FFMPEG_HWACCEL=auto.
_HWACCEL_PREFERENCE = ("videotoolbox", "cuda", "qsv", "vaapi", "d3d11va")

# Coverage floor for sparse-keyframe / short videos: aim for >= 1 frame every
# DETECTION_FLOOR_STEP seconds, but never demand more than DETECTION_FLOOR_MAX.
DETECTION_FLOOR_STEP = float(os.environ.get("FRAMEWISE_DETECTION_FLOOR_STEP", "4"))
DETECTION_FLOOR_MAX = int(os.environ.get("FRAMEWISE_DETECTION_FLOOR_MAX", "30"))

_SOI = b"\xff\xd8"  # JPEG start-of-image marker
_EOI = b"\xff\xd9"  # JPEG end-of-image marker


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise RuntimeError("ffmpeg not found on PATH")
    return exe


def split_mjpeg_stream(buf: bytes) -> list[bytes]:
    """Split a concatenated MJPEG byte stream (ffmpeg `image2pipe`/`mjpeg`
    output) into individual JPEG frames. Each frame runs from an SOI (FFD8)
    marker to the next EOI (FFD9) marker inclusive. A trailing SOI with no EOI
    (truncated tail) is dropped rather than emitted partial."""
    frames: list[bytes] = []
    i = 0
    while True:
        start = buf.find(_SOI, i)
        if start < 0:
            break
        end = buf.find(_EOI, start + 2)
        if end < 0:
            break
        frames.append(buf[start:end + 2])
        i = end + 2
    return frames
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && pytest -q tests/test_keyframes.py`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/media/keyframes.py backend/tests/test_keyframes.py
git commit -m "feat(media): keyframes module + MJPEG stream splitter"
```

---

## Task 2: `showinfo` timestamp parser

**Files:**
- Modify: `backend/framewise/media/keyframes.py`
- Test: `backend/tests/test_keyframes.py`

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_keyframes.py`:
```python
def test_parse_showinfo_pts_extracts_ordered_timestamps():
    # Representative ffmpeg `showinfo` stderr (two output frames).
    stderr = (
        "[Parsed_showinfo_1 @ 0x600] config in time_base: 1/12800\n"
        "[Parsed_showinfo_1 @ 0x600] n:   0 pts:      0 pts_time:0       "
        "duration: 1 pos: 48 fmt:yuvj420p\n"
        "[Parsed_showinfo_1 @ 0x600] n:   1 pts:  25600 pts_time:2.0     "
        "duration: 1 pos: 9001 fmt:yuvj420p\n"
    )
    assert K.parse_showinfo_pts(stderr) == [0.0, 2.0]


def test_parse_showinfo_pts_none_when_no_frames():
    assert K.parse_showinfo_pts("no showinfo lines here") == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && pytest -q tests/test_keyframes.py::test_parse_showinfo_pts_extracts_ordered_timestamps`
Expected: FAIL with `AttributeError: module ... has no attribute 'parse_showinfo_pts'`.

- [ ] **Step 3: Add the parser**

Add `import re` to the imports at the top of `keyframes.py`, then add:
```python
_PTS_RE = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")


def parse_showinfo_pts(stderr: str) -> list[float]:
    """Pull each output frame's `pts_time` (seconds) from ffmpeg `showinfo`
    stderr, in emission order. ffmpeg writes one showinfo line per frame it
    passes through the filter graph, in decode order — the same order frames
    arrive on the image2pipe stdout, so callers pair the two by index."""
    return [float(m.group(1)) for m in _PTS_RE.finditer(stderr)]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && pytest -q tests/test_keyframes.py`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/media/keyframes.py backend/tests/test_keyframes.py
git commit -m "feat(media): parse showinfo pts_time from ffmpeg stderr"
```

---

## Task 3: Frame-selection policy (`select_detection_frames` + `Selection`)

**Files:**
- Modify: `backend/framewise/media/keyframes.py`
- Test: `backend/tests/test_keyframes.py`

This is the core decision logic and the highest-value unit test: given the keyframe timestamps and duration, decide whether to use keyframes (thinned to the cap) or fall back to even linear sampling (sparse keyframes / short video).

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_keyframes.py`:
```python
def test_select_passthrough_when_between_floor_and_cap():
    # 10 keyframes over 100s; floor = min(round(100/4), 30) = 25 -> 10 < 25,
    # so this would be linear. Use a denser set to exercise pass-through:
    kf = [float(i) for i in range(0, 100, 2)]  # 50 keyframes over 100s
    sel = K.select_detection_frames(kf, duration=100.0, cap=600,
                                    floor_step=4.0, floor_max=30)
    assert sel.mode == "keyframe"
    assert sel.keep_indices == tuple(range(50))  # all kept (50 <= cap)


def test_select_thins_to_cap_evenly():
    kf = [float(i) for i in range(1182)]  # dense keyframes
    sel = K.select_detection_frames(kf, duration=5778.0, cap=600,
                                    floor_step=4.0, floor_max=30)
    assert sel.mode == "keyframe"
    assert len(sel.keep_indices) <= 600
    # even stride, spread across the whole set (first and a late index kept)
    assert sel.keep_indices[0] == 0
    assert sel.keep_indices[-1] >= 1000
    assert sel.keep_indices == tuple(sorted(set(sel.keep_indices)))  # strictly increasing


def test_select_falls_back_to_linear_when_keyframes_below_floor():
    kf = [0.0, 30.0, 60.0]  # 3 sparse keyframes over a 120s video
    sel = K.select_detection_frames(kf, duration=120.0, cap=600,
                                    floor_step=4.0, floor_max=30)
    assert sel.mode == "linear"
    assert sel.keep_indices == ()
    assert sel.floor == 30  # min(round(120/4)=30, 30)


def test_select_short_video_floor_is_small():
    sel = K.select_detection_frames([], duration=4.0, cap=600,
                                    floor_step=4.0, floor_max=30)
    assert sel.mode == "linear"
    assert sel.floor == 1  # min(round(4/4)=1, 30)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && pytest -q tests/test_keyframes.py -k select`
Expected: FAIL with `AttributeError: module ... has no attribute 'select_detection_frames'`.

- [ ] **Step 3: Add the selection policy**

Add to `keyframes.py` (`math` and `dataclass` are already imported in Task 1):
```python
@dataclass(frozen=True)
class Selection:
    """Result of the frame-selection policy.

    mode == "keyframe": keep the keyframes at `keep_indices` (indices into the
    keyframe-timestamp list passed in), thinned to <= cap, spread across the
    whole video.
    mode == "linear": too few keyframes for good coverage — the caller samples
    `floor`-ish even timestamps across the whole duration instead."""
    mode: str                      # "keyframe" | "linear"
    keep_indices: tuple[int, ...]  # used when mode == "keyframe"
    floor: int                     # minimum frame count (used when mode == "linear")


def select_detection_frames(keyframe_ts: list[float], duration: float, *,
                            cap: int, floor_step: float, floor_max: int) -> Selection:
    """Decide which frames detection should see.

    Keyframe density is typically comparable to or sparser than the old 0.5 fps
    sampling, so keyframes-as-is usually means fewer frames (a detection-side
    win) with whole-duration coverage. Guardrails: thin to `cap` by even stride
    when there are too many; fall back to even linear sampling when there are
    too few for the coverage floor (short clips, very sparse GOPs)."""
    floor = min(max(1, round(duration / floor_step)), floor_max) if duration > 0 else 1
    n = len(keyframe_ts)
    if n > 0 and n >= floor:
        if n <= cap:
            keep = tuple(range(n))
        else:
            stride = math.ceil(n / cap)
            keep = tuple(range(0, n, stride))[:cap]
        return Selection("keyframe", keep, floor)
    return Selection("linear", (), floor)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && pytest -q tests/test_keyframes.py -k select`
Expected: PASS (4 select tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/media/keyframes.py backend/tests/test_keyframes.py
git commit -m "feat(media): keyframe selection policy (cap thinning + floor fallback)"
```

---

## Task 4: Hardware-accel detection + config

**Files:**
- Modify: `backend/framewise/media/keyframes.py`
- Test: `backend/tests/test_keyframes.py`

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_keyframes.py`:
```python
import pytest


@pytest.fixture(autouse=True)
def _clear_hwaccel_cache():
    K._available_hwaccels.cache_clear()
    yield
    K._available_hwaccels.cache_clear()


def test_detect_hwaccel_auto_picks_preferred_available(monkeypatch):
    monkeypatch.delenv("FRAMEWISE_FFMPEG_HWACCEL", raising=False)
    monkeypatch.setattr(K, "_available_hwaccels", lambda: ("vaapi", "videotoolbox"))
    # videotoolbox ranks above vaapi in _HWACCEL_PREFERENCE
    assert K.detect_hwaccel() == "videotoolbox"


def test_detect_hwaccel_none_when_env_none(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_FFMPEG_HWACCEL", "none")
    monkeypatch.setattr(K, "_available_hwaccels", lambda: ("videotoolbox",))
    assert K.detect_hwaccel() is None


def test_detect_hwaccel_explicit_requires_availability(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_FFMPEG_HWACCEL", "cuda")
    monkeypatch.setattr(K, "_available_hwaccels", lambda: ("videotoolbox",))
    assert K.detect_hwaccel() is None  # cuda not available here
    monkeypatch.setattr(K, "_available_hwaccels", lambda: ("cuda",))
    assert K.detect_hwaccel() == "cuda"


def test_detect_hwaccel_auto_returns_none_when_nothing_available(monkeypatch):
    monkeypatch.delenv("FRAMEWISE_FFMPEG_HWACCEL", raising=False)
    monkeypatch.setattr(K, "_available_hwaccels", lambda: ())
    assert K.detect_hwaccel() is None
```

Note: the `monkeypatch.setattr(K, "_available_hwaccels", ...)` replaces the lru_cache-wrapped function wholesale, so the autouse `cache_clear()` fixture matters only for tests that call the real one.

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && pytest -q tests/test_keyframes.py -k hwaccel`
Expected: FAIL with `AttributeError: module ... has no attribute '_available_hwaccels'`.

- [ ] **Step 3: Add hwaccel detection**

Add to `keyframes.py` (`functools`, `os`, `subprocess` already imported):
```python
@functools.lru_cache(maxsize=1)
def _available_hwaccels() -> tuple[str, ...]:
    """ffmpeg-reported hardware-decode methods (cached). The first stdout line
    is a header ('Hardware acceleration methods:'); the rest are method names.
    Any failure -> () (software only)."""
    try:
        out = subprocess.run([_ffmpeg(), "-hide_banner", "-hwaccels"],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ()
    lines = [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]
    return tuple(lines[1:]) if lines else ()


def detect_hwaccel() -> str | None:
    """Choose an ffmpeg `-hwaccel` value. FRAMEWISE_FFMPEG_HWACCEL:
    'auto' (default) -> first of _HWACCEL_PREFERENCE that ffmpeg supports;
    'none' -> software decode; any other value -> that method if available,
    else None (software)."""
    choice = os.environ.get("FRAMEWISE_FFMPEG_HWACCEL", "auto").strip().lower()
    if choice == "none":
        return None
    avail = _available_hwaccels()
    if choice != "auto":
        return choice if choice in avail else None
    return next((h for h in _HWACCEL_PREFERENCE if h in avail), None)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && pytest -q tests/test_keyframes.py -k hwaccel`
Expected: PASS (4 hwaccel tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/media/keyframes.py backend/tests/test_keyframes.py
git commit -m "feat(media): ffmpeg hardware-decode detection + FRAMEWISE_FFMPEG_HWACCEL"
```

---

## Task 5: Single-pass keyframe extractor (`extract_keyframe_jpegs`)

**Files:**
- Modify: `backend/framewise/media/keyframes.py`
- Test: `backend/tests/test_keyframes.py`

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_keyframes.py` (top-level imports `subprocess`, `shutil`, `pytest` — add any missing):
```python
def _make_keyframe_clip(path, seconds=6, fps=10, gop=10):
    """A short H.264 clip with a forced keyframe every `gop` frames, so
    keyframe extraction is deterministic (keyframes at t = 0, gop/fps, ...)."""
    ff = shutil.which("ffmpeg")
    if ff is None:
        pytest.skip("ffmpeg not on PATH")
    subprocess.run(
        [ff, "-y", "-f", "lavfi", "-i",
         f"testsrc=duration={seconds}:size=320x240:rate={fps}",
         "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
         str(path)],
        check=True, capture_output=True)
    return path


def test_extract_keyframe_jpegs_returns_paired_ts_and_bytes(tmp_path):
    clip = _make_keyframe_clip(tmp_path / "kf.mp4", seconds=6, fps=10, gop=10)
    out = K.extract_keyframe_jpegs(clip, width=320, hwaccel=None)
    # 6s @ 10fps, keyframe every 10 frames -> ~6 keyframes (allow EOF jitter).
    assert 5 <= len(out) <= 7
    ts = [t for t, _ in out]
    assert ts == sorted(ts)
    assert all(jpg.startswith(b"\xff\xd8") and jpg.endswith(b"\xff\xd9")
               for _, jpg in out)


def test_extract_keyframe_jpegs_software_fallback_on_hwaccel_failure(tmp_path, monkeypatch):
    clip = _make_keyframe_clip(tmp_path / "kf2.mp4", seconds=4, fps=10, gop=10)
    calls = []
    real_run = subprocess.run

    def fake_run(cmd, *a, **kw):
        calls.append(cmd)
        # First call carries a bogus hwaccel -> simulate ffmpeg failure.
        if "-hwaccel" in cmd:
            raise subprocess.CalledProcessError(1, cmd, b"", b"hwaccel boom")
        return real_run(cmd, *a, **kw)

    monkeypatch.setattr(K.subprocess, "run", fake_run)
    out = K.extract_keyframe_jpegs(clip, width=320, hwaccel="bogusaccel")
    assert len(out) >= 1                       # software retry produced frames
    assert any("-hwaccel" in c for c in calls)  # tried hwaccel first
    assert any("-hwaccel" not in c for c in calls)  # then software
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && pytest -q tests/test_keyframes.py -k extract`
Expected: FAIL with `AttributeError: module ... has no attribute 'extract_keyframe_jpegs'`.

- [ ] **Step 3: Add the extractor**

Add to `keyframes.py`:
```python
def extract_keyframe_jpegs(path: Path, width: int, *,
                           hwaccel: str | None) -> list[tuple[float, bytes]]:
    """Decode ONLY the video's keyframes in a single ffmpeg pass and return
    (pts_seconds, jpeg_bytes) per keyframe, in ascending time order.

    `-skip_frame nokey` makes the decoder skip non-keyframes (no inter-frame
    decode). The frames are scaled to `width` and piped back as a concatenated
    MJPEG stream on stdout; `showinfo` prints each frame's pts_time to stderr in
    the same (decode) order, so we pair stdout JPEGs with stderr timestamps by
    index. On a hardware-decode failure we retry once in software."""
    cmd = [_ffmpeg(), "-hide_banner", "-nostdin"]
    if hwaccel:
        cmd += ["-hwaccel", hwaccel]
    cmd += ["-skip_frame", "nokey", "-i", str(path),
            "-an", "-fps_mode", "passthrough",
            "-vf", f"scale={width}:-2,showinfo",
            "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"]
    try:
        out = subprocess.run(cmd, check=True, capture_output=True, timeout=600)
    except subprocess.CalledProcessError:
        if hwaccel:  # retry once in software before giving up
            return extract_keyframe_jpegs(path, width, hwaccel=None)
        raise
    jpegs = split_mjpeg_stream(out.stdout)
    pts = parse_showinfo_pts(out.stderr.decode("utf-8", "replace"))
    # Defensive: pair by index, truncating to the shorter list if ffmpeg's
    # stdout/stderr counts ever diverge.
    m = min(len(jpegs), len(pts))
    return list(zip(pts[:m], jpegs[:m]))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && pytest -q tests/test_keyframes.py -k extract`
Expected: PASS (2 extract tests). These shell out to real ffmpeg.

- [ ] **Step 5: Run the whole keyframes file**

Run: `cd backend && pytest -q tests/test_keyframes.py`
Expected: PASS (all keyframes tests).

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/media/keyframes.py backend/tests/test_keyframes.py
git commit -m "feat(media): single-pass keyframe JPEG extractor with software fallback"
```

---

## Task 6: Rewrite `sample_detection_frames` to orchestrate keyframes

**Files:**
- Modify: `backend/framewise/media/frames.py:73-86`
- Test: `backend/tests/test_media_frames.py`

- [ ] **Step 1: Baseline — confirm existing frame tests pass**

Run: `cd backend && pytest -q tests/test_media_frames.py`
Expected: PASS (3 tests). If not, STOP and report BLOCKED.

- [ ] **Step 2: Write the new failing tests**

Append to `backend/tests/test_media_frames.py`:
```python
import shutil
import subprocess
import pytest


def _keyframe_clip(path, seconds, fps=10, gop=10):
    ff = shutil.which("ffmpeg")
    if ff is None:
        pytest.skip("ffmpeg not on PATH")
    subprocess.run(
        [ff, "-y", "-f", "lavfi", "-i",
         f"testsrc=duration={seconds}:size=320x240:rate={fps}",
         "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
         str(path)],
        check=True, capture_output=True)
    return path


def test_detection_frames_keyframe_path_caps_and_spreads(tmp_path, data_dir):
    # 6s clip, keyframe every 1s -> ~6 keyframes. cap=4 thins by stride.
    clip = _keyframe_clip(tmp_path / "kf.mp4", seconds=6)
    frames = sample_detection_frames(clip, duration=6.0, data_dir=data_dir,
                                     max_frames=4)
    assert 1 <= len(frames) <= 4
    ts = [t for t, _ in frames]
    assert ts == sorted(ts)
    assert all(is_valid_sha(sha) for _, sha in frames)


def test_detection_frames_linear_fallback_for_sparse_keyframes(tmp_path, data_dir):
    # One keyframe over an 8s clip (giant GOP) -> below floor -> linear path.
    clip = _keyframe_clip(tmp_path / "sparse.mp4", seconds=8, gop=1000)
    frames = sample_detection_frames(clip, duration=8.0, data_dir=data_dir,
                                     fps_cap=0.5, max_frames=600)
    # floor = min(round(8/4)=2, 30) = 2; linear sampling gives at least floor.
    assert len(frames) >= 2
    ts = [t for t, _ in frames]
    assert ts == sorted(ts)
    # whole-duration coverage: a sampled ts lands in the back half (> 4s),
    # which the OLD first-1200s logic guaranteed only by accident.
    assert max(ts) > 4.0
    assert all(is_valid_sha(sha) for _, sha in frames)


def test_detection_frames_zero_duration_returns_empty(tmp_path, data_dir):
    clip = _keyframe_clip(tmp_path / "z.mp4", seconds=2)
    assert sample_detection_frames(clip, duration=0.0, data_dir=data_dir) == []
```

- [ ] **Step 3: Run new tests to verify they fail**

Run: `cd backend && pytest -q tests/test_media_frames.py -k "keyframe_path or linear_fallback"`
Expected: FAIL — the current `sample_detection_frames` ignores keyframes (uses old even-sampling), so `linear_fallback`'s `max(ts) > 4.0` assertion fails (old logic samples first 1200s but for an 8s clip it actually covers it — adjust expectation only if needed) and `keyframe_path` behavior differs. (If both happen to pass against the old code, that's fine — they still must pass against the new code in Step 5.)

- [ ] **Step 4: Rewrite `sample_detection_frames`**

In `backend/framewise/media/frames.py`, add to the imports near the top:
```python
from framewise.media.keyframes import (
    DETECTION_FLOOR_MAX,
    DETECTION_FLOOR_STEP,
    detect_hwaccel,
    extract_keyframe_jpegs,
    select_detection_frames,
)
```
Then replace the entire `sample_detection_frames` function (lines 73-86) with:
```python
def sample_detection_frames(path: Path, duration: float, data_dir: Path,
                            fps_cap: float = 0.5, max_frames: int = 600,
                            width: int = 1280) -> list[tuple[float, str]]:
    """Frames for face detection, keyframe-anchored. A single ffmpeg pass
    decodes only the video's keyframes (cheap — no inter-frame decode), then we
    keep them spread across the whole duration, thinned to `max_frames`.
    Keyframes are typically as sparse as or sparser than the old 0.5 fps
    sampling, so this usually means fewer (and cleaner) frames for detection.

    Short clips / very sparse GOPs fall back to even linear sampling at
    `fps_cap` (bounded by a coverage floor and `max_frames`) so brief videos
    still get dense coverage. Output contract is unchanged: ascending
    (timestamp, content-address sha) pairs, JPEGs persisted as DETECTION."""
    if duration <= 0:
        return []

    keyframes = extract_keyframe_jpegs(path, width, hwaccel=detect_hwaccel())
    sel = select_detection_frames(
        [ts for ts, _ in keyframes], duration,
        cap=max_frames, floor_step=DETECTION_FLOOR_STEP, floor_max=DETECTION_FLOOR_MAX)

    if sel.mode == "keyframe":
        kept = [keyframes[i] for i in sel.keep_indices]
        result = [(ts, save_image_bytes(data_dir, ArtifactKind.DETECTION, jpg))
                  for ts, jpg in kept]
    else:
        # Even linear sampling across the WHOLE duration (fixes the old
        # first-1200s truncation), at least `floor` frames, capped.
        step = 1.0 / fps_cap if fps_cap > 0 else duration
        count = max(sel.floor, max(1, int(duration // step)))
        count = min(count, max_frames)
        cstep = duration / count
        timestamps = [round(min(i * cstep + cstep / 2, max(duration - 0.001, 0.0)), 3)
                      for i in range(count)]
        result = _extract_frames(path, timestamps, data_dir,
                                 ArtifactKind.DETECTION, width)

    return sorted(result, key=lambda r: r[0])
```
Leave `_grab`, `_extract_frames`, `sample_preview_frames`, and `_FRAME_WORKERS` unchanged — the linear fallback reuses `_extract_frames`.

- [ ] **Step 5: Run the new + existing frame tests**

Run: `cd backend && pytest -q tests/test_media_frames.py`
Expected: PASS (6 tests). The keyframe path produces ascending content-addressed frames; the linear fallback covers the whole duration.

- [ ] **Step 6: Run the pipeline integration + faces handler regressions**

Run: `cd backend && pytest -q tests/test_pipeline_integration.py tests/test_faces_handlers.py`
Expected: PASS — detection still receives `DetectionFrame` rows with valid `(ts, image_sha)`; the `(ts, sha)` contract is unchanged so `detect_faces` and `hero.py` are unaffected.

- [ ] **Step 7: Commit**

```bash
git add backend/framewise/media/frames.py backend/tests/test_media_frames.py
git commit -m "perf(media): keyframe-anchored single-pass detection-frame sampling"
```

---

## Task 7: Baseline-diff validation harness

**Files:**
- Create: `benchmarks/validate_keyframe_sampling.py`
- Create: `benchmarks/tests/test_validate_keyframe_sampling.py`

The harness compares the NEW sampling against the live baseline DB on a sample of videos: per-video **face count** and **within-video cluster count** (a backend-independent proxy for "distinct people visible"), plus **sample** and **detect** wall-times. Detection runs through `LocalBackend` so the harness does not depend on the (currently down) remote GPU box — frame *selection* quality is what's under test, and that is independent of where inference runs.

- [ ] **Step 1: Write the failing smoke test**

Create `benchmarks/tests/test_validate_keyframe_sampling.py`:
```python
import numpy as np

from validate_keyframe_sampling import within_video_cluster_count


def test_within_video_cluster_count_groups_identical_vectors():
    # Two tight clusters of 3 identical unit vectors each -> 2 clusters.
    a = np.zeros(512, dtype=np.float32); a[0] = 1.0
    b = np.zeros(512, dtype=np.float32); b[1] = 1.0
    mat = np.stack([a, a, a, b, b, b])
    assert within_video_cluster_count(mat) == 2


def test_within_video_cluster_count_empty_is_zero():
    assert within_video_cluster_count(np.empty((0, 512), dtype=np.float32)) == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd benchmarks && python -m pytest -q tests/test_validate_keyframe_sampling.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'validate_keyframe_sampling'`.

- [ ] **Step 3: Create `benchmarks/validate_keyframe_sampling.py`**

```python
"""Validate keyframe-anchored detection-frame sampling against the live
baseline DB (the run that produced the original face set).

For a sample of videos, compare the NEW `sample_detection_frames` +
LocalBackend detection against the baseline's stored faces:
  - faces per video (are we detecting roughly the same faces?)
  - within-video cluster count (a backend-independent proxy for "distinct
    people visible in this video", using the production greedy threshold)
  - sample + detect wall-time (the speed win)

Detection runs locally (LocalBackend) on purpose: frame SELECTION is what's
under test, and detection output is a deterministic function of the frames +
model regardless of where inference runs, so this needs no remote GPU box.

Usage (from backend/ venv active, run from repo root or backend/):
    python benchmarks/validate_keyframe_sampling.py \
        --baseline-db ~/.framewise-remote/data/framewise.db \
        --data-dir /tmp/kf-validate --videos 25 [--seed 0]

Results print as a table and are written to results/keyframe_validation.json.
"""
import argparse
import json
import retired embedded database3
import time
from pathlib import Path

import cv2
import numpy as np

from framewise.contracts.embeddings import unpack_embedding
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.faces import cluster_config as cfg
from framewise.faces.core import greedy_threshold_labels
from framewise.faces.inference import LocalBackend
from framewise.media.frames import sample_detection_frames


def within_video_cluster_count(mat: np.ndarray) -> int:
    """Distinct people proxy: greedy threshold grouping over one video's face
    embeddings, counting non-noise clusters. Same algo/threshold as production
    batch grouping so baseline vs new are apples-to-apples."""
    if len(mat) == 0:
        return 0
    labels = greedy_threshold_labels(
        mat, threshold=cfg.CLUSTER_COS,
        min_cluster_size=cfg.HDBSCAN_MIN_CLUSTER_SIZE)
    return len({lbl for lbl in labels if lbl >= 0})


def _baseline_rows(db: Path, sample: int, seed: int):
    """Return [(video_id, abs_path, duration, baseline_face_count)] for a
    deterministic sample of videos that have at least one baseline face."""
    con = retired embedded database3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = con.execute(
            "SELECT v.id, v.abs_path, v.duration, COUNT(f.id) AS nfaces "
            "FROM videos v JOIN faces f ON f.video_id = v.id "
            "WHERE v.duration IS NOT NULL "
            "GROUP BY v.id HAVING nfaces > 0 ORDER BY v.id").fetchall()
    finally:
        con.close()
    rng = np.random.default_rng(seed)
    idx = rng.permutation(len(rows))[:sample]
    return [rows[i] for i in sorted(idx)]


def _baseline_embeddings(db: Path, video_id: int) -> np.ndarray:
    con = retired embedded database3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        blobs = con.execute(
            "SELECT embedding FROM faces WHERE video_id = ?", (video_id,)).fetchall()
    finally:
        con.close()
    if not blobs:
        return np.empty((0, 512), dtype=np.float32)
    return np.stack([unpack_embedding(b[0]) for b in blobs])


def _new_run(abs_path: str, duration: float, data_dir: Path, backend: LocalBackend):
    """Run NEW sampling + local detection; return (faces_matrix, sample_s, detect_s)."""
    t0 = time.perf_counter()
    frames = sample_detection_frames(Path(abs_path), duration, data_dir)
    sample_s = time.perf_counter() - t0

    imgs = []
    for _, sha in frames:
        img = cv2.imread(str(artifact_path(data_dir, ArtifactKind.DETECTION, sha)))
        if img is not None:
            imgs.append(img)
    t1 = time.perf_counter()
    results = backend.process_frames(imgs) if imgs else []
    detect_s = time.perf_counter() - t1

    embs = [r.embedding for frame in results for r in frame]
    mat = np.stack(embs) if embs else np.empty((0, 512), dtype=np.float32)
    return mat, sample_s, detect_s


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline-db", required=True, type=Path)
    ap.add_argument("--data-dir", required=True, type=Path)
    ap.add_argument("--videos", type=int, default=25)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path, default=Path("results/keyframe_validation.json"))
    args = ap.parse_args()
    args.data_dir.mkdir(parents=True, exist_ok=True)

    backend = LocalBackend()
    rows = _baseline_rows(args.baseline_db, args.videos, args.seed)
    out = []
    print(f"{'video':40s} {'base_f':>7s} {'new_f':>6s} {'base_c':>7s} "
          f"{'new_c':>6s} {'samp_s':>7s} {'det_s':>6s}")
    for vid, abs_path, duration, base_faces in rows:
        if not Path(abs_path).exists():
            print(f"{Path(abs_path).name[:40]:40s}  MISSING FILE")
            continue
        base_c = within_video_cluster_count(_baseline_embeddings(args.baseline_db, vid))
        mat, samp_s, det_s = _new_run(abs_path, duration, args.data_dir, backend)
        new_c = within_video_cluster_count(mat)
        rec = {"video_id": vid, "name": Path(abs_path).name,
               "baseline_faces": int(base_faces), "new_faces": int(len(mat)),
               "baseline_clusters": base_c, "new_clusters": new_c,
               "sample_s": round(samp_s, 2), "detect_s": round(det_s, 2)}
        out.append(rec)
        print(f"{rec['name'][:40]:40s} {base_faces:7d} {len(mat):6d} "
              f"{base_c:7d} {new_c:6d} {samp_s:7.2f} {det_s:6.2f}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=2))
    if out:
        agg = lambda k: sum(r[k] for r in out)
        print(f"\nTOTAL  baseline_faces={agg('baseline_faces')} "
              f"new_faces={agg('new_faces')}  "
              f"baseline_clusters={agg('baseline_clusters')} "
              f"new_clusters={agg('new_clusters')}  "
              f"sample_s={agg('sample_s'):.1f} detect_s={agg('detect_s'):.1f}")
    print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run the smoke test to verify it passes**

Run: `cd benchmarks && python -m pytest -q tests/test_validate_keyframe_sampling.py`
Expected: PASS (2 tests). Run with the backend venv active so `framewise` imports resolve — the harness depends on it. The empty `benchmarks/conftest.py` adds the benchmarks dir to `sys.path`, so `import validate_keyframe_sampling` resolves.

- [ ] **Step 5: Commit**

```bash
git add benchmarks/validate_keyframe_sampling.py benchmarks/tests/test_validate_keyframe_sampling.py
git commit -m "feat(benchmarks): keyframe-sampling baseline-diff validation harness"
```

---

## Task 8: Full backend suite green + acceptance run

**Files:** none (verification only)

- [ ] **Step 1: Run the whole backend suite**

Run: `cd backend && pytest tests/ -W ignore >/dev/null 2>&1; echo rc=$?`
Expected: `rc=0`. The `(ts, sha)` contract is unchanged, so callers (`media/handlers.py`, `detect_faces`, `hero.py`) and their tests stay green; new behavior is covered by `test_keyframes.py` and the new `test_media_frames.py` cases.

- [ ] **Step 2: Acceptance — run the validation harness against the live baseline**

This step needs the live baseline DB at `~/.framewise-remote/data/framewise.db` (the 272-video run). Detection runs locally, so the remote GPU box is NOT required.

Run (backend venv active):
```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
python benchmarks/validate_keyframe_sampling.py \
    --baseline-db ~/.framewise-remote/data/framewise.db \
    --data-dir /tmp/kf-validate --videos 25
```
**Acceptance:** aggregate `new_clusters` is not meaningfully below `baseline_clusters` (per-video drops of 0-1 on small counts are noise; a systematic collapse is a regression), and `sample_s` is materially lower than the ~20.6 s/video baseline. Report the table. If distinct identities regress, raise `FRAMEWISE_DETECTION_FLOOR_STEP` lower (denser floor) or `FRAMEWISE_DETECTION_FLOOR_MAX` and re-run before merge.

- [ ] **Step 3: Commit (only if Step 1/2 required a fix)** — otherwise skip.

---

## Notes for the implementer

- **Why one pass that may over-extract:** when a video has more keyframes than `max_frames`, the single pass still decodes+encodes all of them and the selection discards the surplus. Keyframe *decode* is cheap and most real videos have fewer keyframes than the 600 cap (measured 264-436 on 27-54 min clips), so this is simpler than a two-phase ffprobe→select→extract and rarely wastes work. If profiling later shows a hot case (very high keyframe density), revisit with an ffprobe-driven `select` filter.
- **Marker-split fallback:** if real-world MJPEG output ever trips `split_mjpeg_stream` (e.g. embedded JPEG thumbnails — not produced by `scale`+`mjpeg`, but possible with odd inputs), the documented fallback is writing frames to a temp dir via `-f image2 tmp/%06d.jpg` and reading them back in order. Keep `split_mjpeg_stream` unit-tested at boundaries.
- **Do not** change `sample_preview_frames` or the `(ts, sha)` contract — `detect_faces` and `hero.py` depend on persisted `ArtifactKind.DETECTION` JPEGs.
