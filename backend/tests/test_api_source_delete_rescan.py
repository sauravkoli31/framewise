from fastapi.testclient import TestClient
from sqlalchemy import select, func
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, Job
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "m")); (tmp_path / "m").mkdir()
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed(eng):
    with make_session_factory(eng)() as s:
        src = Source(label="A", root_path="/a"); s.add(src); s.flush()
        s.add(Video(source_id=src.id, abs_path="/a/v", content_hash="h", filename="a.mp4")); s.commit()
        return src.id


def test_delete_source_endpoint(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path); sid = _seed(eng); h = {"origin": "http://localhost"}
    try:
        r = client.request("DELETE", f"/api/sources/{sid}", headers=h)
        assert r.status_code == 200 and r.json()["data"]["deleted"] is True
        with make_session_factory(eng)() as s:
            assert s.get(Source, sid) is None
            assert s.scalar(select(func.count()).select_from(Video)) == 0
        assert client.request("DELETE", "/api/sources/9999", headers=h).status_code == 404
    finally:
        get_engine.cache_clear()


def test_rebuild_endpoint(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path); sid = _seed(eng); h = {"origin": "http://localhost"}
    try:
        r = client.post(f"/api/sources/{sid}/rebuild", json={}, headers=h)
        assert r.status_code == 200 and r.json()["data"]["rebuilt"] is True
        with make_session_factory(eng)() as s:
            assert s.get(Source, sid) is not None                          # source kept
            assert s.scalar(select(func.count()).select_from(Video)) == 0   # videos purged
            assert s.scalar(select(func.count()).select_from(Job).where(Job.type == "scan_source")) == 1  # re-enqueued
        assert client.post("/api/sources/9999/rebuild", json={}, headers=h).status_code == 404
    finally:
        get_engine.cache_clear()
