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


def test_make_preview_webp_single_frame_is_still_animated(tmp_path):
    p = tmp_path / "one.jpg"
    _jpeg(p, "red")
    data = make_preview_webp([p])
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    assert b"ANIM" in data


def test_make_preview_webp_empty_raises():
    with pytest.raises(ValueError):
        make_preview_webp([])
