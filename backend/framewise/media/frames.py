import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from framewise.contracts.paths import ArtifactKind
from framewise.media.artifacts import save_image_bytes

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
    always produced for any non-empty video (ts=0 always has a frame)."""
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
        except subprocess.CalledProcessError:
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
    """Frames for face detection: even time sampling at `fps_cap` (1 frame /
    (1/fps_cap) seconds), capped at max_frames, at ~720p+ width. Extracted in
    parallel — this is the slowest step for long videos. (Plan 2 may add
    scene-aware selection; even sampling is the robust, deterministic baseline.)"""
    if duration <= 0:
        return []
    step = 1.0 / fps_cap if fps_cap > 0 else duration
    count = min(max_frames, max(1, int(duration // step)))
    timestamps = [round(min(i * step + step / 2, max(duration - 0.001, 0)), 3)
                  for i in range(count)]
    return _extract_frames(path, timestamps, data_dir, ArtifactKind.DETECTION, width)
