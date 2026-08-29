import os
"""GET /sources/{id}/rebuild — rebuild progress contract (§P1.7, Task 12).

Reports the source's rebuild phase + a status breakdown of its videos so the UI
can show progress while an async rebuild runs. Derived read-only from
``Source.status`` + a GROUP BY over the source's videos; never mutates.
"""
import json

from fastapi.testclient import TestClient

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.contracts.enums import JobType, VideoStatus
from framewise.db.models import Base, Job, Source, Video
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", os.environ["FRAMEWISE_DATABASE_URL"])
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed(eng, *, status: str, video_statuses: list[str]) -> int:
    with make_session_factory(eng)() as s:
        src = Source(label="A", root_path="/a", status=status, op_job_id=77)
        s.add(src); s.flush()
        for i, vs in enumerate(video_statuses):
            s.add(Video(source_id=src.id, abs_path=f"/a/{i}", content_hash=f"h{i}",
                        filename=f"v{i}.mp4", status=vs))
        s.commit()
        return src.id


def test_purging_source_reports_status(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        sid = _seed(eng, status="rebuild_purging", video_statuses=[])
        r = client.get(f"/api/sources/{sid}/rebuild")
        assert r.status_code == 200
        data = r.json()["data"]
        assert data["status"] == "rebuild_purging"
        assert data["op_job_id"] == 77
        assert data["videos_total"] == 0
        assert data["videos_ready"] == 0
        assert data["paused_reason"] is None
    finally:
        get_engine.cache_clear()


def test_rescanning_reports_video_counts(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        sid = _seed(eng, status="rebuild_rescanning", video_statuses=[
            VideoStatus.READY.value, VideoStatus.READY.value,
            VideoStatus.DETECTING.value, VideoStatus.PENDING.value])
        r = client.get(f"/api/sources/{sid}/rebuild")
        assert r.status_code == 200
        data = r.json()["data"]
        assert data["status"] == "rebuild_rescanning"
        assert data["videos_total"] == 4
        assert data["videos_ready"] == 2
        # No queued DETECT_FACES job for this source -> detection is progressing
        # normally (or hasn't reached detect yet), so NOT paused.
        assert data["paused_reason"] is None
    finally:
        get_engine.cache_clear()


# --- (I3) paused_reason: "waiting on ML" when detection is parked ------------

def _enqueue_detect_faces(eng, video_id: int) -> None:
    with make_session_factory(eng)() as s:
        s.add(Job(type=JobType.DETECT_FACES.value,
                  payload=json.dumps({"video_id": video_id}), status="queued"))
        s.commit()


def test_paused_reason_waiting_on_ml_when_detection_parked(monkeypatch, tmp_path):
    """A rescanning source with a live video parked in DETECTING AND a queued
    (not-progressing) DETECT_FACES job for it is waiting on a down remote -> the
    progress endpoint surfaces ``paused_reason="waiting on ML"`` so the UI can say so
    instead of looking silently stuck."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        sid = _seed(eng, status="rebuild_rescanning", video_statuses=[
            VideoStatus.READY.value, VideoStatus.DETECTING.value])
        # find the DETECTING video and park its detect_faces job in the queue.
        with make_session_factory(eng)() as s:
            from sqlalchemy import select
            vid = s.scalar(select(Video.id).where(
                Video.source_id == sid,
                Video.status == VideoStatus.DETECTING.value))
        _enqueue_detect_faces(eng, vid)

        r = client.get(f"/api/sources/{sid}/rebuild")
        assert r.status_code == 200
        assert r.json()["data"]["paused_reason"] == "waiting on ML"
    finally:
        get_engine.cache_clear()


def test_paused_reason_none_when_not_rescanning(monkeypatch, tmp_path):
    """A queued DETECT_FACES + DETECTING video does NOT imply "waiting on ML" outside
    the rescan phase (e.g. a purging source) — paused_reason stays None."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        sid = _seed(eng, status="rebuild_purging", video_statuses=[
            VideoStatus.DETECTING.value])
        with make_session_factory(eng)() as s:
            from sqlalchemy import select
            vid = s.scalar(select(Video.id).where(Video.source_id == sid))
        _enqueue_detect_faces(eng, vid)
        r = client.get(f"/api/sources/{sid}/rebuild")
        assert r.status_code == 200
        assert r.json()["data"]["paused_reason"] is None
    finally:
        get_engine.cache_clear()


def test_unknown_id_404(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        r = client.get("/api/sources/9999/rebuild")
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "source_not_found"
    finally:
        get_engine.cache_clear()


def test_bad_id_404(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        # An id outside legacy database's 64-bit INTEGER range can't resolve -> 404, not 500.
        r = client.get(f"/api/sources/{10**30}/rebuild")
        assert r.status_code == 404
    finally:
        get_engine.cache_clear()
