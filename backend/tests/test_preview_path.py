import pytest
from pathlib import Path
from framewise.contracts.paths import preview_path


def test_preview_path_builds_webp_under_previews(tmp_path):
    ch = "a" * 64
    assert preview_path(tmp_path, ch) == Path(tmp_path) / "previews" / f"{ch}.webp"


def test_preview_path_rejects_bad_hash(tmp_path):
    with pytest.raises(ValueError):
        preview_path(tmp_path, "../etc/passwd")
