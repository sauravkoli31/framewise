from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, WatchHistory
from framewise.db.session import make_session_factory
from sqlalchemy import select, func


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def test_watch_upserts_single_row(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a"); s.add(v); s.commit()
            vid = v.id
        h = {"origin": "http://localhost"}
        client.post(f"/api/videos/{vid}/watch", json={"position_s": 10.0}, headers=h)
        client.post(f"/api/videos/{vid}/watch", json={"position_s": 42.5, "completed": True}, headers=h)
        with make_session_factory(eng)() as s:
            assert s.scalar(select(func.count()).select_from(WatchHistory)) == 1
            wh = s.scalar(select(WatchHistory))
            assert wh.position_s == 42.5 and wh.completed is True
    finally:
        get_engine.cache_clear()


def test_watch_missing_video_404(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/videos/999/watch", json={"position_s": 1.0},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 404
    finally:
        get_engine.cache_clear()


def test_watch_deleted_video_404(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a",
                      deleted=True); s.add(v); s.commit(); vid = v.id
        r = client.post(f"/api/videos/{vid}/watch", json={"position_s": 1.0},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 404   # no writes to tombstoned videos
    finally:
        get_engine.cache_clear()
