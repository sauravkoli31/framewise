from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine


def test_spa_served_from_static_dir_override(monkeypatch, tmp_path):
    static = tmp_path / "spa"; static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>framewise</title>hi")
    monkeypatch.setenv("FRAMEWISE_STATIC_DIR", str(static))
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "m")); (tmp_path / "m").mkdir()
    get_engine.cache_clear()
    client = TestClient(create_app(serve_spa=True), base_url="http://localhost",
                        raise_server_exceptions=False)
    r = client.get("/")
    assert r.status_code == 200 and "framewise" in r.text
    get_engine.cache_clear()
