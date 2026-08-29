import os
"""POST /sources/{id}/rebuild — async rebuild (§P1.8, Task 13).

The rebuild is now fire-and-forget: a typed-confirm gate, then claim
IDLE->REBUILD_PURGING through the state engine and enqueue the async
``REBUILD_SOURCE`` orchestrator job (202). A source already rebuilding coalesces
(returns the in-flight job_id, 200, no second job). The old synchronous
``{rebuilt:true, ...counts}`` body is gone.
"""
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.contracts.enums import JobType
from framewise.db.models import Base, Job, Source
from framewise.db.session import make_session_factory
from framewise.sources import source_ops


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", os.environ["FRAMEWISE_DATABASE_URL"])
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed_idle(eng) -> int:
    with make_session_factory(eng)() as s:
        src = Source(label="A", root_path="/a", status="idle")
        s.add(src); s.commit()
        return src.id


_H = {"origin": "http://localhost"}


def test_confirm_rebuild_on_idle_returns_202_and_queues(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        sid = _seed_idle(eng)
        r = client.post(f"/api/sources/{sid}/rebuild",
                        json={"mode": "rescan", "confirm": "REBUILD"}, headers=_H)
        assert r.status_code == 202, r.text
        data = r.json()["data"]
        assert data["status"] == "rebuild_purging"
        assert isinstance(data["job_id"], int)

        with make_session_factory(eng)() as s:
            # source claimed into REBUILD_PURGING, op_job_id set to the queued job.
            src = s.get(Source, sid)
            assert src.status == "rebuild_purging"
            assert src.op_job_id == data["job_id"]
            # exactly one queued REBUILD_SOURCE job for this source.
            jobs = list(s.scalars(select(Job).where(
                Job.type == JobType.REBUILD_SOURCE.value)))
            assert len(jobs) == 1
            assert jobs[0].id == data["job_id"]
    finally:
        get_engine.cache_clear()


def test_rebuild_on_unavailable_source_claims_and_queues(monkeypatch, tmp_path):
    """C3 regression: a source parked at status='unavailable' (offline mount,
    op_job_id=None) must be RE-CLAIMABLE for rebuild — UNAVAILABLE is a non-busy
    state and the transition table explicitly allows UNAVAILABLE->REBUILD_PURGING
    so a wedged/offline source isn't permanently un-rebuildable. The route used to
    hardcode an IDLE-only claim, so it fell into the coalesce branch and returned
    {job_id: None, already: True} — the rebuild silently never happened. Now it
    claims through source_ops.claim(REBUILD), enqueues, and transitions to
    REBUILD_PURGING."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="off", root_path="/a", status="unavailable")
            s.add(src); s.commit()
            sid = src.id
        r = client.post(f"/api/sources/{sid}/rebuild",
                        json={"mode": "rescan", "confirm": "REBUILD"}, headers=_H)
        assert r.status_code == 202, (
            f"unavailable source must be rebuildable, got {r.status_code}: {r.text}")
        data = r.json()["data"]
        assert data["status"] == "rebuild_purging"
        assert isinstance(data["job_id"], int)
        assert data.get("already") is not True

        with make_session_factory(eng)() as s:
            src = s.get(Source, sid)
            # claimed OUT of unavailable into rebuild_purging, op_job_id recorded.
            assert src.status == "rebuild_purging"
            assert src.op_job_id == data["job_id"]
            jobs = list(s.scalars(select(Job).where(
                Job.type == JobType.REBUILD_SOURCE.value)))
            assert len(jobs) == 1
            assert jobs[0].id == data["job_id"]
    finally:
        get_engine.cache_clear()


def test_no_confirm_400(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        sid = _seed_idle(eng)
        # wrong confirm token
        r = client.post(f"/api/sources/{sid}/rebuild",
                        json={"mode": "rescan", "confirm": "yes"}, headers=_H)
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "confirm_required"
        # missing confirm entirely
        r2 = client.post(f"/api/sources/{sid}/rebuild",
                         json={"mode": "rescan"}, headers=_H)
        assert r2.status_code == 400
        assert r2.json()["error"]["code"] == "confirm_required"
        # nothing was queued and the source stays idle.
        with make_session_factory(eng)() as s:
            assert s.get(Source, sid).status == "idle"
            assert s.scalar(select(func.count()).select_from(Job)) == 0
    finally:
        get_engine.cache_clear()


def test_already_rebuilding_coalesces(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        sid = _seed_idle(eng)
        first = client.post(f"/api/sources/{sid}/rebuild",
                            json={"mode": "rescan", "confirm": "REBUILD"}, headers=_H)
        assert first.status_code == 202
        first_job = first.json()["data"]["job_id"]

        # second request while already rebuilding -> coalesced, no second job.
        second = client.post(f"/api/sources/{sid}/rebuild",
                             json={"mode": "rescan", "confirm": "REBUILD"}, headers=_H)
        assert second.status_code == 200
        data = second.json()["data"]
        assert data["already"] is True
        assert data["job_id"] == first_job
        with make_session_factory(eng)() as s:
            jobs = list(s.scalars(select(Job).where(
                Job.type == JobType.REBUILD_SOURCE.value)))
            assert len(jobs) == 1, "must not enqueue a second rebuild job"
    finally:
        get_engine.cache_clear()


def test_bad_id_404(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/sources/9999/rebuild",
                        json={"mode": "rescan", "confirm": "REBUILD"}, headers=_H)
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "source_not_found"
        # an out-of-range id also 404s, not 500.
        r2 = client.post(f"/api/sources/{10**30}/rebuild",
                         json={"mode": "rescan", "confirm": "REBUILD"}, headers=_H)
        assert r2.status_code == 404
    finally:
        get_engine.cache_clear()


def test_busy_with_other_op_coalesces(monkeypatch, tmp_path):
    """A source busy with a NON-rebuild op (e.g. scanning) is also unclaimable; the
    endpoint coalesces to its in-flight op_job_id rather than starting a rebuild."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        sid = _seed_idle(eng)
        with make_session_factory(eng)() as s:
            assert source_ops.try_transition(
                s, sid, source_ops.SourceState.IDLE,
                source_ops.SourceState.SCANNING,
                worker_id="scanner", job_id=555, lease_seconds=600)
            s.commit()
        r = client.post(f"/api/sources/{sid}/rebuild",
                        json={"mode": "rescan", "confirm": "REBUILD"}, headers=_H)
        assert r.status_code == 200
        assert r.json()["data"]["already"] is True
        assert r.json()["data"]["job_id"] == 555
        with make_session_factory(eng)() as s:
            # still scanning; no rebuild job enqueued.
            assert s.get(Source, sid).status == "scanning"
            assert s.scalar(select(func.count()).select_from(Job).where(
                Job.type == JobType.REBUILD_SOURCE.value)) == 0
    finally:
        get_engine.cache_clear()
