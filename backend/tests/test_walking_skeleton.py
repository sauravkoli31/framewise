from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base
from framewise.contracts.enums import JobType
from framewise.worker.registry import register, HANDLERS
from framewise.worker.loop import run_once


def test_enqueue_via_api_then_worker_processes_then_summary(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://127.0.0.1:8000")
    get_engine.cache_clear()  # fresh engine for this temp data dir
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000",
                        raise_server_exceptions=False)
    engine = get_engine()
    Base.metadata.create_all(engine)

    results = []

    @register(JobType.NOOP)
    def _noop(payload, ctx):
        results.append(payload.get("echo", ""))

    try:
        # 1) enqueue through the API (sanctioned api write)
        r = client.post("/api/jobs/noop", json={"echo": "skeleton"},
                        headers={"origin": "http://127.0.0.1:8000"})
        assert r.status_code == 200 and r.json()["ok"] is True

        # 2) summary shows the queued job
        s1 = client.get("/api/jobs/summary").json()["data"]
        assert s1["totals"]["queued"] >= 1

        # 3) worker processes it
        with engine.connect() as conn:
            assert run_once(conn, "w1") is True
        assert results == ["skeleton"]

        # 4) summary now shows it done
        s2 = client.get("/api/jobs/summary").json()["data"]
        assert s2["totals"]["done"] >= 1
    finally:
        HANDLERS.pop(JobType.NOOP, None)
        get_engine.cache_clear()
