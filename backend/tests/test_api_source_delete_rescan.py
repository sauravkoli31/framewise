import os
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, Job
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", os.environ["FRAMEWISE_DATABASE_URL"])
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "m")); (tmp_path / "m").mkdir()
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed(eng):
    with make_session_factory(eng)() as s:
        src = Source(label="A", root_path="/a"); s.add(src); s.flush()
        s.add(Video(source_id=src.id, abs_path="/a/v", content_hash="h", filename="a.mp4")); s.commit()
        return src.id


def test_delete_source_endpoint(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path); sid = _seed(eng); h = {"origin": "http://localhost"}
    try:
        r = client.request("DELETE", f"/api/sources/{sid}", headers=h)
        assert r.status_code == 200 and r.json()["data"]["deleted"] is True
        with make_session_factory(eng)() as s:
            assert s.get(Source, sid) is None
            assert s.scalar(select(func.count()).select_from(Video)) == 0
        assert client.request("DELETE", "/api/sources/9999", headers=h).status_code == 404
    finally:
        get_engine.cache_clear()


def test_delete_unavailable_source(monkeypatch, tmp_path):
    """C3: a source parked at status='unavailable' (offline mount) must be
    DELETABLE. UNAVAILABLE is a non-busy claimable state, so DELETING claims from
    it (the port's IDLE-only claim wrongly returned 409 source_busy)."""
    client, eng = _client(monkeypatch, tmp_path); h = {"origin": "http://localhost"}
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="off", root_path="/a", status="unavailable")
            s.add(src); s.flush()
            s.add(Video(source_id=src.id, abs_path="/a/v", content_hash="h",
                        filename="a.mp4"))
            s.commit()
            sid = src.id
        r = client.request("DELETE", f"/api/sources/{sid}", headers=h)
        assert r.status_code == 200, (
            f"unavailable source must be deletable, got {r.status_code}: {r.text}")
        assert r.json()["data"]["deleted"] is True
        with make_session_factory(eng)() as s:
            assert s.get(Source, sid) is None
            assert s.scalar(select(func.count()).select_from(Video)) == 0
    finally:
        get_engine.cache_clear()


def test_rebuild_endpoint(monkeypatch, tmp_path):
    """The rebuild endpoint is now ASYNC: a typed-confirm gate, then it claims
    REBUILD_PURGING and enqueues the REBUILD_SOURCE orchestrator (202). The purge +
    rescan run in the worker; nothing is deleted synchronously here."""
    client, eng = _client(monkeypatch, tmp_path); sid = _seed(eng); h = {"origin": "http://localhost"}
    try:
        # No/blank confirm -> 400 confirm_required (no claim, no job).
        bad = client.post(f"/api/sources/{sid}/rebuild", json={"mode": "rescan"}, headers=h)
        assert bad.status_code == 400 and bad.json()["error"]["code"] == "confirm_required"

        r = client.post(f"/api/sources/{sid}/rebuild",
                        json={"mode": "rescan", "confirm": "REBUILD"}, headers=h)
        assert r.status_code == 202
        data = r.json()["data"]
        assert data["status"] == "rebuild_purging" and isinstance(data["job_id"], int)
        with make_session_factory(eng)() as s:
            assert s.get(Source, sid) is not None                          # source kept
            assert s.get(Source, sid).status == "rebuild_purging"          # claimed
            # videos are NOT purged synchronously anymore — the worker does it.
            assert s.scalar(select(func.count()).select_from(Video)) == 1
            # exactly one REBUILD_SOURCE orchestrator job queued.
            assert s.scalar(select(func.count()).select_from(Job).where(
                Job.type == "rebuild_source")) == 1
        # bad id -> 404 (with a valid confirm so the gate passes first).
        assert client.post("/api/sources/9999/rebuild",
                           json={"mode": "rescan", "confirm": "REBUILD"},
                           headers=h).status_code == 404
    finally:
        get_engine.cache_clear()
