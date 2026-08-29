import os
"""Tests for the "external library" model: accept any accessible absolute path
as a source, and confine serving to registered sources.

Task 1 contract:
  (a) absolute path OUTSIDE FRAMEWISE_SOURCE_ROOTS → 200 + stored realpath
  (b) non-existent absolute path → 400
  (c) absolute path that is a FILE → 400
  (d) resolve_video_path: video under a registered source root resolves;
      video outside every registered root raises StreamError.
"""
import pytest
from pathlib import Path
from fastapi.testclient import TestClient

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.player.stream import resolve_video_path, StreamError


def _client(monkeypatch, tmp_path):
    """Mirrors the pattern from test_sources_api.py: isolated engine + TestClient."""
    root = tmp_path / "media"
    (root / "movies").mkdir(parents=True)
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(root))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    Base.metadata.create_all(get_engine())
    return (
        TestClient(create_app(serve_spa=False), base_url="http://localhost",
                   raise_server_exceptions=False),
        root,
    )


# ---------------------------------------------------------------------------
# (a) Absolute path OUTSIDE FRAMEWISE_SOURCE_ROOTS → 200 and stored realpath
# ---------------------------------------------------------------------------

def test_add_absolute_source_outside_roots(monkeypatch, tmp_path):
    """An absolute path NOT under FRAMEWISE_SOURCE_ROOTS must now be accepted
    (was 400 before Task 1)."""
    client, root = _client(monkeypatch, tmp_path)
    try:
        # Build a directory that is completely outside the configured media root.
        external = tmp_path / "external_lib"
        external.mkdir()

        r = client.post(
            "/api/sources",
            json={"sub_path": str(external), "label": "Ext"},
            headers={"origin": "http://localhost"},
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["label"] == "Ext"
        # root_path must be the realpath of the external directory
        assert Path(data["root_path"]).resolve() == external.resolve()

        # Verify via GET /api/sources
        lst = client.get("/api/sources").json()["data"]["items"]
        assert any(Path(s["root_path"]).resolve() == external.resolve() for s in lst)
    finally:
        get_engine.cache_clear()


# ---------------------------------------------------------------------------
# (b) Non-existent absolute path → 400
# ---------------------------------------------------------------------------

def test_add_nonexistent_absolute_path_is_400(monkeypatch, tmp_path):
    client, root = _client(monkeypatch, tmp_path)
    try:
        nonexistent = tmp_path / "does_not_exist"
        assert not nonexistent.exists()

        r = client.post(
            "/api/sources",
            json={"sub_path": str(nonexistent), "label": "Bad"},
            headers={"origin": "http://localhost"},
        )
        assert r.status_code == 400, r.text
        assert r.json()["ok"] is False
    finally:
        get_engine.cache_clear()


# ---------------------------------------------------------------------------
# (c) Absolute path that is a FILE (not a dir) → 400
# ---------------------------------------------------------------------------

def test_add_file_as_source_is_400(monkeypatch, tmp_path):
    client, root = _client(monkeypatch, tmp_path)
    try:
        a_file = tmp_path / "video.mp4"
        a_file.write_bytes(b"\x00")

        r = client.post(
            "/api/sources",
            json={"sub_path": str(a_file), "label": "File"},
            headers={"origin": "http://localhost"},
        )
        assert r.status_code == 400, r.text
        assert r.json()["ok"] is False
    finally:
        get_engine.cache_clear()


# ---------------------------------------------------------------------------
# (d) resolve_video_path serving guard: registered sources are the allowlist
# ---------------------------------------------------------------------------

def _setup_db(tmp_db_url):
    eng = make_engine(tmp_db_url)
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_resolve_video_path_inside_registered_source(tmp_path):
    """A video whose abs_path is under a registered Source.root_path resolves."""
    src_dir = tmp_path / "ext_source"
    src_dir.mkdir()
    video_file = src_dir / "clip.mp4"
    video_file.write_bytes(b"fake")

    Session = _setup_db(os.environ["FRAMEWISE_DATABASE_URL"])
    with Session() as s:
        src = Source(label="ext", root_path=str(src_dir.resolve()))
        s.add(src)
        s.flush()
        v = Video(source_id=src.id, abs_path=str(video_file),
                  content_hash="abc", filename="clip.mp4")
        s.add(v)
        s.commit()

        roots = [Path(src.root_path)]
        result = resolve_video_path(s, v.id, roots)
        assert result == video_file.resolve()


def test_resolve_video_path_outside_registered_sources_raises(tmp_path):
    """A video whose abs_path is NOT under any registered Source.root_path must
    raise StreamError (path-safety guard is intact)."""
    src_dir = tmp_path / "source"
    src_dir.mkdir()
    outside = tmp_path / "secret.mp4"
    outside.write_bytes(b"secret")

    Session = _setup_db(os.environ["FRAMEWISE_DATABASE_URL"])
    with Session() as s:
        src = Source(label="s", root_path=str(src_dir.resolve()))
        s.add(src)
        s.flush()
        v = Video(source_id=src.id, abs_path=str(outside),
                  content_hash="xyz", filename="secret.mp4")
        s.add(v)
        s.commit()

        roots = [Path(src.root_path)]
        with pytest.raises(StreamError):
            resolve_video_path(s, v.id, roots)
