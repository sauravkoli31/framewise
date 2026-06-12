from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    with eng.begin() as c:
        c.execute(Source.__table__.insert().values(label="Movies", root_path="/m"))
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False)


def test_progress_endpoint(monkeypatch, tmp_path):
    r = _client(monkeypatch, tmp_path).get("/api/progress")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    data = body["data"]
    assert "rates" in data and "calibrated" in data["rates"]
    assert "totals" in data and "eta_seconds" in data["totals"]
    assert isinstance(data["sources"], list) and data["sources"][0]["label"] == "Movies"
