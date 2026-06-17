from fastapi.testclient import TestClient
from sqlalchemy import text

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.contracts.enums import JobType
from framewise.db.models import Base
from framewise.db.session import make_session_factory
from framewise.jobs import queue as q


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    Base.metadata.create_all(get_engine())
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False)


def test_retry_failed_requeues_failed_jobs(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    try:
        eng = get_engine()
        # Create one terminally-failed job through the real queue path.
        with make_session_factory(eng)() as s:
            q.enqueue(s, JobType.NOOP, {})
            s.commit()
        with eng.connect() as conn:
            for _ in range(3):
                job = q.claim_next(conn, "w", 60)
                q.fail(conn, job["id"], "boom")

        r = client.post("/api/jobs/retry-failed",
                        headers={"origin": "http://localhost"})
        assert r.status_code == 200
        assert r.json()["data"]["requeued"] == 1

        with eng.connect() as conn:
            status = conn.execute(text("SELECT status FROM jobs LIMIT 1")).scalar()
        assert status == "queued"
    finally:
        get_engine.cache_clear()
