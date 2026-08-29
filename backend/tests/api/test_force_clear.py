import os
"""POST /sources/{id}/force-clear — operator wedge-breaker (§P1.1/§P1.10).

Unconditionally resets a wedged source op back to IDLE (the operator escape hatch
wired over ``source_ops.force_clear``). Use to recover a source stuck in a rebuild
state — e.g. REBUILD_RESCANNING that can't release because a video is parked.
"""
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from framewise.api.app import create_app
from framewise.api.deps import get_engine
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


_H = {"origin": "http://localhost"}


def _seed_wedged(eng) -> int:
    """A source wedged in REBUILD_RESCANNING owned by a (dead) worker, leased."""
    with make_session_factory(eng)() as s:
        src = Source(label="A", root_path="/a", status="idle")
        s.add(src); s.flush()
        assert source_ops.try_transition(
            s, src.id, source_ops.SourceState.IDLE,
            source_ops.SourceState.REBUILD_RESCANNING,
            worker_id="dead-worker", job_id=99, lease_seconds=600)
        s.commit()
        return src.id


def test_force_clear_resets_wedged_source_to_idle(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        sid = _seed_wedged(eng)
        with make_session_factory(eng)() as s:
            assert s.get(Source, sid).status == "rebuild_rescanning"

        r = client.post(f"/api/sources/{sid}/force-clear", headers=_H)
        assert r.status_code == 200, r.text
        assert r.json()["data"]["cleared"] is True

        with make_session_factory(eng)() as s:
            src = s.get(Source, sid)
            assert src.status == "idle"
            assert src.op_worker_id is None
            assert src.op_job_id is None
            assert src.op_lease_until is None
    finally:
        get_engine.cache_clear()


def test_force_clear_unknown_id_404(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/sources/9999/force-clear", headers=_H)
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "source_not_found"
        # an out-of-range id also 404s, not 500.
        r2 = client.post(f"/api/sources/{10**30}/force-clear", headers=_H)
        assert r2.status_code == 404
        with make_session_factory(eng)() as s:
            assert s.scalar(select(func.count()).select_from(Job)) == 0
    finally:
        get_engine.cache_clear()
