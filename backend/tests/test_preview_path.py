import pytest
from pathlib import Path
from framewise.contracts.identity import content_hash
from framewise.contracts.paths import preview_path


def test_preview_path_builds_webp_under_previews(tmp_path):
    ch = "a" * 16  # 16-char xxh64 hexdigest, as content_hash() produces
    assert preview_path(tmp_path, ch) == Path(tmp_path) / "previews" / f"{ch}.webp"


def test_preview_path_accepts_real_content_hash(tmp_path):
    """Producer/validator contract: preview_path must accept whatever
    content_hash() emits (xxh64, 16 hex chars), or hover previews 404."""
    f = tmp_path / "clip.mp4"
    f.write_bytes(b"some video bytes")
    ch = content_hash(f)
    assert preview_path(tmp_path, ch) == Path(tmp_path) / "previews" / f"{ch}.webp"


def test_preview_path_rejects_bad_hash(tmp_path):
    with pytest.raises(ValueError):
        preview_path(tmp_path, "../etc/passwd")
