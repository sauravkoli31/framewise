from framewise.sources.walk import discover_videos, VIDEO_EXTENSIONS


def test_discovers_only_video_files_recursively(tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.MKV").write_bytes(b"x")   # case-insensitive
    (tmp_path / "notes.txt").write_bytes(b"x")
    (tmp_path / "image.jpg").write_bytes(b"x")
    found = sorted(p.name for p in discover_videos(tmp_path))
    assert found == ["a.mp4", "b.MKV"]


def test_extension_set_includes_common_containers():
    for ext in (".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"):
        assert ext in VIDEO_EXTENSIONS
