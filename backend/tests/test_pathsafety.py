import pytest
from framewise.contracts.pathsafety import resolve_under_roots, PathSafetyError


def test_allows_file_inside_root(tmp_path):
    root = tmp_path / "media"; root.mkdir()
    f = root / "clip.mp4"; f.write_bytes(b"x")
    assert resolve_under_roots(str(f), [root]) == f.resolve()


def test_rejects_traversal(tmp_path):
    root = tmp_path / "media"; root.mkdir()
    outside = tmp_path / "secret.txt"; outside.write_bytes(b"x")
    with pytest.raises(PathSafetyError):
        resolve_under_roots(str(root / ".." / "secret.txt"), [root])


def test_rejects_symlink_escape(tmp_path):
    root = tmp_path / "media"; root.mkdir()
    secret = tmp_path / "secret.txt"; secret.write_bytes(b"x")
    link = root / "link.mp4"; link.symlink_to(secret)
    with pytest.raises(PathSafetyError):
        resolve_under_roots(str(link), [root])


def test_rejects_when_no_roots(tmp_path):
    f = tmp_path / "x"; f.write_bytes(b"y")
    with pytest.raises(PathSafetyError):
        resolve_under_roots(str(f), [])
