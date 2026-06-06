import pytest


@pytest.fixture()
def tmp_db_url(tmp_path):
    return f"sqlite:///{tmp_path / 'framewise.db'}"


import shutil
import subprocess
from pathlib import Path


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
    """Factory: make a small real H.264/AAC mp4 with the given name/seconds.
    Each unique name produces distinct content (different sine frequency) so
    multiple clips in the same test don't hash-deduplicate in upsert_video."""
    def _make(name: str = "clip.mp4", seconds: int = 2) -> Path:
        out = tmp_path / name
        # Vary the sine frequency by name so clips with different names have
        # different content hashes (prevents content-hash deduplication in tests
        # that create multiple clips, e.g. test_pipeline_integration).
        freq = 440 + (hash(name) % 1000)
        subprocess.run([
            _ffmpeg(), "-y", "-f", "lavfi", "-i",
            f"testsrc=duration={seconds}:size=320x240:rate=10",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-shortest", str(out),
        ], check=True, capture_output=True)
        return out
    return _make


@pytest.fixture()
def faces_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "fixtures" / "faces"


@pytest.fixture()
def face_image(faces_dir):
    """Factory returning the path to a named fixture face image."""
    def _get(name: str) -> Path:
        p = faces_dir / name
        if not p.exists():
            pytest.skip(f"face fixture {name} not present")
        return p
    return _get


@pytest.fixture()
def face_clip(tmp_path, faces_dir):
    """Factory: loop a public-domain fixture face jpg into a short H.264 clip so
    the real detect/embed/cluster pipeline has a face to find on sampled frames."""
    def _make(face_file: str, out_name: str, seconds: int = 3) -> Path:
        src = faces_dir / face_file
        if not src.exists():
            pytest.skip(f"face fixture {face_file} not present")
        out = tmp_path / out_name
        subprocess.run([
            _ffmpeg(), "-y", "-loop", "1", "-i", str(src),
            "-t", str(seconds), "-r", "10",
            "-vf", "scale=480:480:force_original_aspect_ratio=increase,crop=480:480",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", str(out),
        ], check=True, capture_output=True)
        return out
    return _make
