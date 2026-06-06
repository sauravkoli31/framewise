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
