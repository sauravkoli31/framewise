import io
from pathlib import Path

import pytest
from PIL import Image

from framewise.media.preview import make_preview_webp


def _jpeg(path: Path, color: str) -> None:
    Image.new("RGB", (320, 180), color).save(path, format="JPEG")


def _frame_durations(data: bytes) -> list[int]:
    """Per-frame display durations (ms) read straight from each WebP ANMF chunk
    — the value browsers use for frame timing. (Pillow 12's reader drops the
    duration on read-back, so we parse the bytes.) ANMF layout: 4-byte fourCC,
    4-byte size, 12 bytes of X/Y/W/H, then the 24-bit LE duration."""
    out, i = [], 0
    while (j := data.find(b"ANMF", i)) >= 0:
        out.append(int.from_bytes(data[j + 20:j + 23], "little"))
        i = j + 4
    return out


def test_make_preview_webp_returns_animated_webp(tmp_path):
    paths = []
    for i, c in enumerate(["red", "green", "blue", "yellow"]):
        p = tmp_path / f"f{i}.jpg"; _jpeg(p, c); paths.append(p)
    data = make_preview_webp(paths)
    # WebP container magic + animation marker.
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    assert b"ANIM" in data


def test_make_preview_webp_holds_each_frame_at_least_one_second(tmp_path):
    """Each frame must stay on screen >=1s before changing — the hover preview
    cycled too fast at 100ms/frame."""
    paths = []
    for i, c in enumerate(["red", "green", "blue", "yellow"]):
        p = tmp_path / f"f{i}.jpg"; _jpeg(p, c); paths.append(p)
    durations = _frame_durations(make_preview_webp(paths))
    assert durations and min(durations) >= 1000, durations


def test_preview_loop_respects_1s_per_image_and_30s_cap():
    """User spec: exactly 1s per image, and the whole loop stays within 30s.
    The loop is at most PREVIEW_FRAME_COUNT frames * FRAME_HOLD_MS, so guard
    both constants — bumping the sampled-frame count past 30 would break it."""
    from framewise.media.preview import FRAME_HOLD_MS
    from framewise.media.handlers import PREVIEW_FRAME_COUNT
    assert FRAME_HOLD_MS == 1000                          # 1 second per image
    assert PREVIEW_FRAME_COUNT * FRAME_HOLD_MS <= 30_000  # whole loop <= 30s


def test_make_preview_webp_single_frame_is_still_animated(tmp_path):
    p = tmp_path / "one.jpg"
    _jpeg(p, "red")
    data = make_preview_webp([p])
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    assert b"ANIM" in data


def test_make_preview_webp_empty_raises():
    with pytest.raises(ValueError):
        make_preview_webp([])
