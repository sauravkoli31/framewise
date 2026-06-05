from pathlib import Path
from framewise.config import Settings


def test_source_roots_are_realpathed_and_listed(tmp_path, monkeypatch):
    real = tmp_path / "media"
    real.mkdir()
    link = tmp_path / "media-link"
    link.symlink_to(real)
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", f"{link}:{real}")
    s = Settings()
    # symlinked + duplicate roots collapse to the single canonical realpath
    assert s.source_roots == [real.resolve()]
    assert all(isinstance(p, Path) and p.is_absolute() for p in s.source_roots)


def test_defaults(monkeypatch):
    monkeypatch.delenv("FRAMEWISE_SOURCE_ROOTS", raising=False)
    s = Settings()
    assert s.bind_host == "127.0.0.1"
    assert s.source_roots == []
    assert s.password_hash is None
