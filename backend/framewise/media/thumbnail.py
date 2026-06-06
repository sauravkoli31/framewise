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
