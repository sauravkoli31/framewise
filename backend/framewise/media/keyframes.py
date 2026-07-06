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
import re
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


# ffmpeg emits fixed-point pts_time; the optional exponent is defensive so a
# scientific-notation value would never be silently truncated to its mantissa.
_PTS_RE = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?)")


def parse_showinfo_pts(stderr: str) -> list[float]:
    """Pull each output frame's `pts_time` (seconds) from ffmpeg `showinfo`
    stderr, in emission order. ffmpeg writes one showinfo line per frame it
    passes through the filter graph, in decode order — the same order frames
    arrive on the image2pipe stdout, so callers pair the two by index."""
    return [float(m.group(1)) for m in _PTS_RE.finditer(stderr)]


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


def extract_keyframe_jpegs(path: Path, width: int, *, hwaccel: str | None,
                           frame_ceiling: int | None = None) -> list[tuple[float, bytes]]:
    """Decode ONLY the video's keyframes in a single ffmpeg pass and return
    (pts_seconds, jpeg_bytes) per keyframe, in ascending time order.

    `-skip_frame nokey` makes the decoder skip non-keyframes (no inter-frame
    decode). The frames are scaled to `width` and piped back as a concatenated
    MJPEG stream on stdout; `showinfo` prints each frame's pts_time to stderr in
    the same (decode) order, so we pair stdout JPEGs with stderr timestamps by
    index. On a hardware-decode failure we retry once in software.

    `frame_ceiling` bounds ffmpeg's OUTPUT frame count (`-frames:v`): the whole
    MJPEG stream is buffered in stdout, and on all-intra footage (ProRes, many
    screen recordings) `-skip_frame nokey` skips nothing, so an unbounded pass
    would buffer every decoded frame (multi-GB). Callers must pick a ceiling
    that exceeds the keyframe count of normal GOP footage so it only truncates
    the pathological all-intra case."""
    cmd = [_ffmpeg(), "-hide_banner", "-nostdin"]
    if hwaccel:
        cmd += ["-hwaccel", hwaccel]
    cmd += ["-skip_frame", "nokey", "-i", str(path),
            "-an", "-fps_mode", "passthrough"]
    if frame_ceiling is not None:
        cmd += ["-frames:v", str(frame_ceiling)]
    cmd += ["-vf", f"scale={width}:-2,showinfo",
            "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"]
    try:
        out = subprocess.run(cmd, check=True, capture_output=True, timeout=600)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        # Retry once in software before giving up (a hung/failed GPU decode
        # should not fail the whole job when CPU decode can still succeed).
        if hwaccel:
            return extract_keyframe_jpegs(path, width, hwaccel=None,
                                          frame_ceiling=frame_ceiling)
        raise
    jpegs = split_mjpeg_stream(out.stdout)
    pts = parse_showinfo_pts(out.stderr.decode("utf-8", "replace"))
    # Defensive: pair by index, truncating to the shorter list if ffmpeg's
    # stdout/stderr counts ever diverge.
    m = min(len(jpegs), len(pts))
    return list(zip(pts[:m], jpegs[:m]))
