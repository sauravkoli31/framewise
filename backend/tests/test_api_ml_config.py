from fastapi.testclient import TestClient

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    Base.metadata.create_all(get_engine())
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False)


def test_get_defaults_local(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    try:
        r = c.get("/api/ml-config")
        assert r.status_code == 200
        body = r.json()["data"]
        assert body["mode"] == "local" and body["token_set"] is False
        assert "remote_token" not in body  # never echoed
    finally:
        get_engine.cache_clear()


def test_put_then_get_redacts_token(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    try:
        # `gpu.invalid` never resolves (RFC 6761), so the SSRF guard's
        # resolve-then-check treats it as a non-internal target and stores it.
        r = c.put("/api/ml-config", json={"mode": "remote",
                  "remote_uri": "http://gpu.invalid:8001", "remote_token": "secret",
                  "timeout_seconds": 30, "batch_size": 8},
                  headers={"origin": "http://localhost"})
        assert r.status_code == 200
        body = c.get("/api/ml-config").json()["data"]
        assert body["mode"] == "remote" and body["remote_uri"] == "http://gpu.invalid:8001"
        assert body["token_set"] is True and body["batch_size"] == 8
        assert "secret" not in r.text and "secret" not in c.get("/api/ml-config").text
    finally:
        get_engine.cache_clear()
