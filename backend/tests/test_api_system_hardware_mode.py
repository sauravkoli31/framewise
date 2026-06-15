from fastapi.testclient import TestClient

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("FRAMEWISE_ML_REMOTE_URI", raising=False)
    get_engine.cache_clear()
    Base.metadata.create_all(get_engine())
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False)


def test_hardware_local_mode(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    try:
        body = c.get("/api/system/hardware").json()["data"]
        assert body["mode"] == "local" and body["health"] == "healthy"
        assert "accelerator" in body and "metrics" in body
    finally:
        get_engine.cache_clear()


def test_hardware_remote_unreachable(monkeypatch, tmp_path):
    # Point at a dead remote -> mode remote, health unreachable (no crash).
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_URI", "http://127.0.0.1:9")  # closed port
    get_engine.cache_clear()
    eng = get_engine()  # builds engine at tmp_path/framewise.db
    from framewise.db.models import AppConfig
    from framewise.db.session import make_session_factory
    Base.metadata.create_all(eng)
    with make_session_factory(eng)() as s:
        # Use merge so it works even if the key already exists (e.g. from
        # a prior call_app startup that seeded defaults).
        s.merge(AppConfig(key="ml.mode", value="remote"))
        s.commit()
    c = TestClient(create_app(serve_spa=False), base_url="http://localhost",
                   raise_server_exceptions=False)
    try:
        body = c.get("/api/system/hardware").json()["data"]
        assert body["mode"] == "remote" and body["health"] == "unreachable"
    finally:
        get_engine.cache_clear()
