from fastapi.testclient import TestClient
from framewise.api.app import create_app


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    # base_url must be an allowed host (TestClient defaults to "testserver",
    # which the HostOriginGuard would reject).
    return TestClient(create_app(), base_url="http://localhost",
                      raise_server_exceptions=False)


def test_health_ok(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    r = c.get("/api/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_bad_host_header_rejected(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    r = c.get("/api/health", headers={"host": "evil.example.com"})
    assert r.status_code == 400


def test_mutating_route_requires_same_origin(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    r = c.post("/api/jobs/noop", json={"echo": "x"},
               headers={"origin": "http://evil.example.com"})
    assert r.status_code == 403


def test_same_origin_mutation_allowed(monkeypatch, tmp_path):
    from framewise.api.deps import get_engine
    from framewise.db.models import Base
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    try:
        Base.metadata.create_all(get_engine())
        c = TestClient(create_app(), base_url="http://localhost",
                       raise_server_exceptions=False)
        r = c.post("/api/jobs/noop", json={"echo": "x"},
                   headers={"origin": "http://localhost"})
        assert r.status_code == 200 and r.json()["data"]["queued"] is True
    finally:
        get_engine.cache_clear()
