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
    count = min(max_frames, max(1, int(duration // step)))
    out: list[tuple[float, str]] = []
    for i in range(count):
        ts = round(min(i * step + step / 2, max(duration - 0.001, 0)), 3)
        sha = save_image_bytes(data_dir, ArtifactKind.DETECTION, _grab(path, ts, width))
        out.append((ts, sha))
    return out
