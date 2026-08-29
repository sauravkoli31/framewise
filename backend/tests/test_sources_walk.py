import os
import threading

import framewise.sources.walk as walk
from framewise.sources.walk import VIDEO_EXTENSIONS, discover_videos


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


def test_metadata_discovery_returns_cached_stat(tmp_path):
    video = tmp_path / "movie.mp4"
    video.write_bytes(b"metadata-once")

    records = list(walk.discover_video_entries(tmp_path, workers=2))

    assert len(records) == 1
    assert records[0].path == video
    assert records[0].stat.st_size == 13


def test_directory_workers_enumerate_sibling_directories_concurrently(monkeypatch):
    barrier = threading.Barrier(2, timeout=1)

    class FakeEntry:
        def __init__(self, name, path, is_dir):
            self.name = name
            self.path = path
            self._is_dir = is_dir

        def is_dir(self, follow_symlinks=False):
            return self._is_dir

        def is_file(self, follow_symlinks=False):
            return False

    class FakeScandir:
        def __init__(self, path):
            self.path = str(path)

        def __enter__(self):
            if self.path != "/root":
                barrier.wait()
            if self.path == "/root":
                return iter([FakeEntry("a", "/root/a", True),
                             FakeEntry("b", "/root/b", True)])
            return iter([])

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(os, "scandir", FakeScandir)

    assert list(walk.discover_video_entries("/root", workers=2)) == []


def test_walk_errors_are_bounded_but_count_every_failure():
    errors = walk.WalkErrors(max_items=2)
    for index in range(5):
        errors.record(f"failure-{index}")

    assert list(errors) == ["failure-0", "failure-1"]
    assert errors.total == 5
    assert errors.dropped == 3
