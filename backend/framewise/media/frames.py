import math
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from framewise.contracts.paths import ArtifactKind
from framewise.media.artifacts import save_image_bytes
from framewise.media.keyframes import (
    DETECTION_FLOOR_MAX,
    DETECTION_FLOOR_STEP,
    detect_hwaccel,
    extract_keyframe_jpegs,
    select_detection_frames,
)

# Frame extraction is ffmpeg-subprocess-bound, so a thread pool gives real
# parallelism: each `ffmpeg` runs in its own process and the GIL is released
# while Python waits on it. One ffmpeg per frame, capped at this many at once.
# Tune with FRAMEWISE_FRAME_WORKERS (default: min(8, cpu count)).
_FRAME_WORKERS = max(1, int(os.environ.get(
    "FRAMEWISE_FRAME_WORKERS", min(8, os.cpu_count() or 4))))


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise RuntimeError("ffmpeg not found on PATH")
    return exe


def _grab(path: Path, ts: float, width: int) -> bytes:
    """Extract one JPEG frame near `ts`. Seeking very close to (or past) EOF —
    which happens for short clips and low-fps videos when an even-sampling
    timestamp lands past the last decodable frame — makes ffmpeg emit nothing or
    exit non-zero. Fall back to progressively earlier timestamps so a frame is
    always produced for any non-empty video (ts=0 always has a frame).

    A hung seek (TimeoutExpired) must retry like a failed one: letting it
    propagate would abort _extract_frames' executor map and fail the whole
    SAMPLE_FRAMES job when an earlier timestamp could still succeed."""
    for attempt_ts in (ts, max(0.0, ts - 0.5), 0.0):
        try:
            out = subprocess.run(
                [_ffmpeg(), "-nostdin", "-y", "-ss", str(attempt_ts), "-i", str(path),
                 "-frames:v", "1", "-vf", f"scale={width}:-2",
                 "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
                check=True, capture_output=True, timeout=60,
            )
            if out.stdout:
                return out.stdout
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            continue
    raise RuntimeError(f"could not extract a frame from {path} near ts={ts}")


def _extract_frames(path: Path, timestamps: list[float], data_dir: Path,
                    kind: ArtifactKind, width: int) -> list[tuple[float, str]]:
    """Grab + content-address a frame at each timestamp IN PARALLEL, returning
    (ts, sha) pairs in timestamp order. Exceptions propagate (the first failure
    fails the job), matching the serial behaviour. Saves are content-addressed
    and atomic, so concurrent writes are safe."""
    if not timestamps:
        return []

    def work(ts: float) -> tuple[float, str]:
        return (ts, save_image_bytes(data_dir, kind, _grab(path, ts, width)))

    workers = min(_FRAME_WORKERS, len(timestamps))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        # ex.map preserves input order and re-raises the first task exception.
        return list(ex.map(work, timestamps))


def sample_preview_frames(path: Path, duration: float, n: int,
                          data_dir: Path, width: int = 320) -> list[tuple[float, str]]:
    """n low-res frames at even timestamps (UI hover-scrub only)."""
    if duration <= 0 or n <= 0:
        return []
    timestamps = [round(duration * (i + 0.5) / n, 3) for i in range(n)]
    return _extract_frames(path, timestamps, data_dir, ArtifactKind.PREVIEW, width)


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

    # Bound the keyframe pass so all-intra footage (every frame a keyframe)
    # can't buffer the whole video in RAM. Normal GOP footage emits keyframes
    # at <= ~1/s, so a ceiling of ceil(duration) never truncates it and the
    # selection below sees the exact same list as an unbounded pass; the
    # 4*max_frames floor keeps enough surplus on short clips for the even
    # stride thinning to still spread across what was collected.
    ceiling = max(4 * max_frames, math.ceil(duration))
    keyframes = extract_keyframe_jpegs(path, width, hwaccel=detect_hwaccel(),
                                       frame_ceiling=ceiling)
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

    # Both paths already build ascending output; sort defensively so the
    # ascending-timestamp contract holds even if a source ever reorders.
    return sorted(result, key=lambda r: r[0])
