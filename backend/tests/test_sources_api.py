from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base


def _client(monkeypatch, tmp_path):
    root = tmp_path / "media"; (root / "movies").mkdir(parents=True)
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(root))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    Base.metadata.create_all(get_engine())
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), root


def test_add_and_list_sources(monkeypatch, tmp_path):
    client, root = _client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/sources",
                        json={"sub_path": str(root / "movies"), "label": "Movies"},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 200 and r.json()["data"]["label"] == "Movies"
        lst = client.get("/api/sources").json()["data"]["items"]
        assert len(lst) == 1 and lst[0]["label"] == "Movies"
    finally:
        get_engine.cache_clear()


def test_add_source_enqueues_scan(monkeypatch, tmp_path):
    """Adding a source auto-starts processing: a SCAN_SOURCE job is enqueued for
    the new source so the worker discovers + processes its videos without a
    separate manual rescan."""
    import json
    from sqlalchemy import select
    from framewise.contracts.enums import JobType
    from framewise.db.models import Job
    from framewise.db.session import make_session_factory
    client, root = _client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/sources",
                        json={"sub_path": str(root / "movies"), "label": "Movies"},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 200
        sid = r.json()["data"]["id"]
        with make_session_factory(get_engine())() as s:
            jobs = list(s.scalars(
                select(Job).where(Job.type == JobType.SCAN_SOURCE.value)))
        assert len(jobs) == 1
        assert json.loads(jobs[0].payload)["source_id"] == sid
    finally:
        get_engine.cache_clear()


def test_add_source_outside_root_is_400(monkeypatch, tmp_path):
    client, root = _client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/sources",
                        json={"sub_path": str(tmp_path / "elsewhere"), "label": "x"},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 400 and r.json()["ok"] is False
    finally:
        get_engine.cache_clear()


def test_rescan_nonexistent_source_is_404(monkeypatch, tmp_path):
    client, root = _client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/sources/999/rescan", headers={"origin": "http://localhost"})
        assert r.status_code == 404 and r.json()["ok"] is False
    finally:
        get_engine.cache_clear()
