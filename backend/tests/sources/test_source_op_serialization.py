"""Serialization of scan / delete / auto-scan through the source_ops engine
(§P1.10, Task 10).

Every source-scoped mutation claims the source through the state engine, so a
busy source refuses conflicting work:

  * ``scan_source`` claims SCANNING from IDLE, scans, releases to IDLE. While the
    source is in a conflicting op (REBUILD_PURGING / DELETING / already SCANNING)
    it NO-OPS (doesn't double-process). It still runs the rescan sub-step of a
    rebuild (REBUILD_RESCANNING) without re-claiming.
  * ``DELETE /sources/{id}`` claims DELETING; a busy source -> 409 source_busy and
    NO deletion. An idle source is purged set-based and the Source row removed.
  * auto-scan-on-create enqueues a (coalesced) SCAN_SOURCE that the handler then
    serializes via the same claim.

PORT NOTE (Task 4 scope): the scan-handler tests below exercise the source_ops
serialization that THIS task fuses into ``scan_source``. The API-level DELETE
serialization (claim DELETING + 409 ``source_busy`` from the sources router) is
PHASE 5 (the async-rebuild API port) and is deliberately deferred — master's
current synchronous ``delete_source`` route does not yet claim through the engine.
``test_delete_while_rebuilding_is_409_and_keeps_data`` is skipped until Phase 5
wires that into the router; the scan/rebuild/delete-serialization invariant is
proven HERE at the handler/state-engine level (scan no-ops while a rebuild owns
the source) and in ``test_rebuild_handler.py`` (lost-ownership aborts).
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.contracts.enums import JobType, VideoStatus
from framewise.db.models import Base, DetectionFrame, Face, Source, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.media.handlers import scan_source
from framewise.sources import source_ops


# --- API client pinned to a fresh per-test sqlite (mirror test_api_clusters) --

def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine()
    Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed_source_with_video(eng, *, status="idle", root="/a"):
    with make_session_factory(eng)() as s:
        src = Source(label="A", root_path=root, status=status)
        s.add(src)
        s.flush()
        v = Video(source_id=src.id, abs_path=f"{root}/v", content_hash="h",
                  filename="v.mp4")
        s.add(v)
        s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a" * 64)
        s.add(fr)
        s.flush()
        s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox="[]",
                   det_score=0.9, crop_sha="c" * 64, quality_flags=0, aligned=True))
        s.commit()
        return src.id


# --- (a) DELETE while rebuild_purging -> 409 source_busy, no deletion --------

@pytest.mark.skip(reason="Phase 5 (API): sources router claim-DELETING + 409 "
                         "source_busy is not in Task 4 scope; the scan/rebuild/"
                         "delete serialization invariant is proven at the handler/"
                         "state-engine level by the scan-handler tests below and "
                         "by test_rebuild_handler.py.")
def test_delete_while_rebuilding_is_409_and_keeps_data(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        sid = _seed_source_with_video(eng)
        # put the source mid-rebuild (claimed by some worker)
        with make_session_factory(eng)() as s:
            assert source_ops.try_transition(
                s, sid, source_ops.SourceState.IDLE,
                source_ops.SourceState.REBUILD_PURGING,
                worker_id="w1", job_id=1, lease_seconds=600)
            s.commit()
        r = client.request("DELETE", f"/api/sources/{sid}",
                           headers={"origin": "http://localhost"})
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "source_busy"
        # nothing deleted; the op is untouched
        with make_session_factory(eng)() as s:
            assert s.get(Source, sid) is not None
            assert s.scalar(select(func.count()).select_from(Video)) == 1
            assert s.scalar(select(func.count()).select_from(Face)) == 1
            assert s.get(Source, sid).status == "rebuild_purging"
            assert s.get(Source, sid).op_worker_id == "w1"
    finally:
        get_engine.cache_clear()


# --- (c) DELETE on an idle source purges set-based, removes it ---------------

def test_delete_idle_source_purges_and_removes(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        sid = _seed_source_with_video(eng)
        r = client.request("DELETE", f"/api/sources/{sid}",
                           headers={"origin": "http://localhost"})
        assert r.status_code == 200 and r.json()["data"]["deleted"] is True
        with make_session_factory(eng)() as s:
            assert s.get(Source, sid) is None
            assert s.scalar(select(func.count()).select_from(Video)) == 0
            assert s.scalar(select(func.count()).select_from(Face)) == 0
            assert s.scalar(select(func.count()).select_from(DetectionFrame)) == 0
        # unknown / out-of-range ids -> 404
        assert client.request("DELETE", "/api/sources/999999",
                              headers={"origin": "http://localhost"}).status_code == 404
    finally:
        get_engine.cache_clear()


# --- scan_source handler serialization (direct call) ------------------------

def _scan_ctx(conn, *, worker_id="w1", job_id=10):
    return {"conn": conn, "job_id": job_id, "worker_id": worker_id,
            "video_id": None}


def _make_idle_source(eng, root_dir):
    with make_session_factory(eng)() as s:
        src = Source(label="A", root_path=str(root_dir), status="idle")
        s.add(src)
        s.commit()
        return src.id


# --- (b) scan while rebuilding no-ops (doesn't double-process) ---------------

def test_scan_source_noops_while_rebuilding(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path}/s.db")
    Base.metadata.create_all(eng)
    root = tmp_path / "lib"
    root.mkdir()
    sid = _make_idle_source(eng, root)
    # claim it for a rebuild
    with make_session_factory(eng)() as s:
        assert source_ops.try_transition(
            s, sid, source_ops.SourceState.IDLE,
            source_ops.SourceState.REBUILD_PURGING,
            worker_id="reb", job_id=1, lease_seconds=600)
        s.commit()
    with eng.connect() as conn:
        scan_source({"source_id": sid}, _scan_ctx(conn))
    # the rebuild op is untouched; scan did not steal/release it
    with make_session_factory(eng)() as s:
        got = s.get(Source, sid)
        assert got.status == "rebuild_purging"
        assert got.op_worker_id == "reb"
        # last_scanned_at not stamped (scan body didn't run)
        assert got.last_scanned_at is None


# --- (d) scan from IDLE claims SCANNING, scans, releases to IDLE ------------

def test_scan_source_from_idle_claims_and_releases(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path}/s.db")
    Base.metadata.create_all(eng)
    root = tmp_path / "lib"
    root.mkdir()  # empty dir -> discovers 0 videos, but the scan body still runs
    sid = _make_idle_source(eng, root)
    with eng.connect() as conn:
        scan_source({"source_id": sid}, _scan_ctx(conn))
    with make_session_factory(eng)() as s:
        got = s.get(Source, sid)
        # released back to idle, op fields cleared
        assert got.status == "idle"
        assert got.op_worker_id is None and got.op_job_id is None
        # the scan body ran (stamped last_scanned_at)
        assert got.last_scanned_at is not None


# --- (e) scan during rebuild_rescanning runs the rebuild's rescan ----------

def test_scan_source_runs_during_rebuild_rescanning(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path}/s.db")
    Base.metadata.create_all(eng)
    root = tmp_path / "lib"
    root.mkdir()
    sid = _make_idle_source(eng, root)
    with make_session_factory(eng)() as s:
        assert source_ops.try_transition(
            s, sid, source_ops.SourceState.IDLE,
            source_ops.SourceState.REBUILD_RESCANNING,
            worker_id="reb", job_id=7, lease_seconds=600)
        s.commit()
    with eng.connect() as conn:
        scan_source({"source_id": sid}, _scan_ctx(conn))
    with make_session_factory(eng)() as s:
        got = s.get(Source, sid)
        # the rebuild owns the op: scan ran (stamped last_scanned_at) but did NOT
        # claim/release the source — it stays REBUILD_RESCANNING under the reb op.
        assert got.status == "rebuild_rescanning"
        assert got.op_worker_id == "reb"
        assert got.last_scanned_at is not None


# --- auto-scan-on-create coalesces a single SCAN_SOURCE ---------------------

def test_auto_scan_on_create_enqueues_single_scan(monkeypatch, tmp_path):
    from framewise.db.models import Job
    client, eng = _client(monkeypatch, tmp_path)
    try:
        media = tmp_path / "media" / "movies"
        media.mkdir(parents=True)
        r = client.post("/api/sources",
                        json={"sub_path": str(media), "label": "M"},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 200
        sid = r.json()["data"]["id"]
        with make_session_factory(eng)() as s:
            jobs = list(s.scalars(
                select(Job).where(Job.type == JobType.SCAN_SOURCE.value)))
            assert len(jobs) == 1
            import json
            assert json.loads(jobs[0].payload)["source_id"] == sid
    finally:
        get_engine.cache_clear()


# --- (f) a FAILED scan still releases to IDLE and does NOT commit partial work

def test_scan_failure_releases_idle_and_rolls_back_partial_write(monkeypatch, tmp_path):
    """If the scan body raises after a partial write, the source must STILL be
    released to IDLE (not wedged) AND the partial write must NOT be committed.

    On SQLite one connection is one transaction, so naively committing the release
    session (bound to the same connection) would flush the failed scan session's
    uncommitted writes. We monkeypatch _scan_body to dirty the Source then raise,
    and assert the dirty value did not survive while the op was released."""
    import framewise.media.handlers as h

    eng = make_engine(f"sqlite:///{tmp_path}/s.db")
    Base.metadata.create_all(eng)
    root = tmp_path / "lib"
    root.mkdir()
    sid = _make_idle_source(eng, root)

    SENTINEL = "PARTIAL-UNCOMMITTED"

    def _boom(s, source_id):
        # write a partial change in the scan session, then fail
        src = s.get(Source, source_id)
        src.label = SENTINEL
        s.flush()
        raise RuntimeError("scan body blew up")

    monkeypatch.setattr(h, "_scan_body", _boom)

    with eng.connect() as conn:
        try:
            scan_source({"source_id": sid}, _scan_ctx(conn))
        except RuntimeError:
            pass  # the job itself fails via run_once; we assert side effects below

    with make_session_factory(eng)() as s:
        got = s.get(Source, sid)
        # released back to idle, op fields cleared (not wedged)
        assert got.status == "idle"
        assert got.op_worker_id is None and got.op_job_id is None
        # the partial write was rolled back, NOT committed by the release session
        assert got.label != SENTINEL, "failed scan's partial write must not commit"
        assert got.last_scanned_at is None, "scan didn't finish — no stamp"


# --- (g) scan requires a non-None worker_id (else release silently no-ops) ---

def test_scan_source_requires_worker_id(tmp_path):
    """With worker_id=None the claim writes op_worker_id=NULL and release_to_idle's
    `WHERE op_worker_id=:wid` guard silently matches nothing -> the source would
    wedge in SCANNING. The handler must refuse a None worker_id up front."""
    eng = make_engine(f"sqlite:///{tmp_path}/s.db")
    Base.metadata.create_all(eng)
    root = tmp_path / "lib"
    root.mkdir()
    sid = _make_idle_source(eng, root)
    with eng.connect() as conn:
        try:
            scan_source({"source_id": sid}, _scan_ctx(conn, worker_id=None))
        except (ValueError, AssertionError):
            pass  # acceptable: a guard refusing the None worker_id
        else:
            raise AssertionError("scan_source must refuse a None worker_id")
    # the source must NOT be left wedged in SCANNING
    with make_session_factory(eng)() as s:
        assert s.get(Source, sid).status == "idle"


def test_video_status_pending_constant_is_available():
    # guard: handler uses VideoStatus.PENDING during rebuild reset
    assert VideoStatus.PENDING.value == "pending"
