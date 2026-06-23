import os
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


def test_skips_hidden_dirs(tmp_path):
    """Files inside hidden dirs (name starts with '.') must NOT be yielded."""
    (tmp_path / ".Trash").mkdir()
    (tmp_path / ".Trash" / "x.mp4").write_bytes(b"x")
    (tmp_path / "visible").mkdir()
    (tmp_path / "visible" / "a.mp4").write_bytes(b"x")
    found = sorted(p.name for p in discover_videos(tmp_path))
    assert found == ["a.mp4"], f"Expected only visible file, got {found}"


def test_skips_known_junk_dirs(tmp_path):
    """Files inside known junk/system dirs like @eaDir must NOT be yielded."""
    (tmp_path / "@eaDir").mkdir()
    (tmp_path / "@eaDir" / "y.mp4").write_bytes(b"x")
    (tmp_path / "$RECYCLE.BIN").mkdir()
    (tmp_path / "$RECYCLE.BIN" / "z.mkv").write_bytes(b"x")
    (tmp_path / "real.mp4").write_bytes(b"x")
    found = sorted(p.name for p in discover_videos(tmp_path))
    assert found == ["real.mp4"], f"Expected only real.mp4, got {found}"


def test_unreadable_subdir_does_not_abort(tmp_path):
    """An unreadable subdir must be silently skipped; other videos still found."""
    bad = tmp_path / "no_access"
    bad.mkdir()
    (bad / "hidden.mp4").write_bytes(b"x")
    (tmp_path / "good.mp4").write_bytes(b"x")
    # Make the dir unreadable. On systems where the process runs as root
    # (chmod 000 is irrelevant), we can't test the error path — skip that
    # sub-assert only (but still verify good.mp4 is found).
    os.chmod(bad, 0o000)
    try:
        found = sorted(p.name for p in discover_videos(tmp_path))
        # good.mp4 must always be found
        assert "good.mp4" in found, f"good.mp4 missing from {found}"
        # If we're NOT root, hidden.mp4 inside the locked dir must be absent
        if os.getuid() != 0:
            assert "hidden.mp4" not in found, (
                f"hidden.mp4 should not be readable from locked dir, got {found}"
            )
    finally:
        os.chmod(bad, 0o755)  # restore so tmp_path cleanup works
