from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    root = tmp_path / "media"; root.mkdir()
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(root))
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng, root


def test_stream_supports_range(monkeypatch, tmp_path):
    client, eng, root = _client(monkeypatch, tmp_path)
    try:
        data = b"0123456789" * 100
        f = root / "a.mp4"; f.write_bytes(data)
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path=str(root)); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path=str(f), content_hash="h", filename="a.mp4"); s.add(v); s.commit()
            vid = v.id
        full = client.get(f"/api/videos/{vid}/stream")
        assert full.status_code == 200 and len(full.content) == len(data)
        part = client.get(f"/api/videos/{vid}/stream", headers={"Range": "bytes=0-9"})
        assert part.status_code == 206 and part.content == data[0:10]
        assert "bytes" in part.headers.get("content-range", "")
    finally:
        get_engine.cache_clear()


def test_stream_missing_video_404(monkeypatch, tmp_path):
    client, eng, root = _client(monkeypatch, tmp_path)
    try:
        assert client.get("/api/videos/999/stream").status_code == 404
    finally:
        get_engine.cache_clear()


def test_stream_deleted_video_404(monkeypatch, tmp_path):
    client, eng, root = _client(monkeypatch, tmp_path)
    try:
        f = root / "a.mp4"; f.write_bytes(b"x" * 10)
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path=str(root)); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path=str(f), content_hash="h", filename="a.mp4",
                      deleted=True); s.add(v); s.commit()
            vid = v.id
        assert client.get(f"/api/videos/{vid}/stream").status_code == 404
    finally:
        get_engine.cache_clear()


def test_stream_path_outside_roots_404(monkeypatch, tmp_path):
    client, eng, root = _client(monkeypatch, tmp_path)
    try:
        outside = tmp_path / "secret.mp4"; outside.write_bytes(b"x" * 10)  # NOT under root
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path=str(root)); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path=str(outside), content_hash="h", filename="x"); s.add(v); s.commit()
            vid = v.id
        assert client.get(f"/api/videos/{vid}/stream").status_code == 404  # path-safety blocks it
    finally:
        get_engine.cache_clear()
