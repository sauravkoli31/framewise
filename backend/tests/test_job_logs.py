import os
from datetime import datetime, timezone

from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, Job, JobLog
from framewise.jobs.logs import log_event, build_activity_snapshot


def _setup(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def test_log_event_writes_and_snapshot_cursors(tmp_path):
    eng, Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="clip.mp4"); s.add(v); s.flush()
        vid = v.id
        s.add(Job(type="probe", payload=f'{{"video_id": {vid}}}', status="running", started_at=v.added_at))
        s.add(Job(type="thumbnail", payload=f'{{"video_id": {vid}}}', status="done", finished_at=v.added_at))
        s.commit()
    with eng.connect() as conn:
        log_event(conn, "probe", "started", video_id=vid, job_id=1)
        log_event(conn, "probe", "boom", level="error", video_id=vid, job_id=1)
    with Session() as s:
        snap = build_activity_snapshot(s, after_log_id=0)
        assert snap["totals"]["running"] == 1 and snap["totals"]["done"] == 1
        assert snap["running"][0]["filename"] == "clip.mp4" and snap["running"][0]["type"] == "probe"
        assert [l["message"] for l in snap["logs"]] == ["started", "boom"]
        assert snap["logs"][1]["level"] == "error"
        cursor = snap["last_log_id"]
        # cursoring returns only new logs
        assert build_activity_snapshot(s, after_log_id=cursor)["logs"] == []


def test_activity_snapshot_marks_database_timestamps_as_utc(tmp_path):
    eng, Session = _setup(tmp_path)
    utc_time = datetime(2026, 8, 31, 12, 34, 56, tzinfo=timezone.utc)
    with Session() as s:
        s.add(Job(type="probe", payload="{}", status="running",
                  created_at=utc_time, started_at=utc_time))
        s.add(JobLog(kind="probe", message="started", created_at=utc_time))
        s.commit()

    with Session() as s:
        snapshot = build_activity_snapshot(s)

    assert snapshot["running"][0]["created_at"] == "2026-08-31T12:34:56+00:00"
    assert snapshot["running"][0]["started_at"] == "2026-08-31T12:34:56+00:00"
    assert snapshot["logs"][0]["created_at"] == "2026-08-31T12:34:56+00:00"


def test_fail_stamps_finished_at_only_when_terminal(tmp_path):
    from framewise.jobs import queue as q
    eng, Session = _setup(tmp_path)
    with Session() as s:
        s.add(Job(type="probe", payload="{}", status="running", attempts=3, max_attempts=3))  # terminal
        s.add(Job(type="probe", payload="{}", status="running", attempts=1, max_attempts=3))  # will requeue
        s.commit()
    with eng.connect() as conn:
        q.fail(conn, 1, "boom"); q.fail(conn, 2, "transient")
    with Session() as s:
        terminal = s.get(Job, 1); requeued = s.get(Job, 2)
        assert terminal.status == "failed" and terminal.finished_at is not None
        assert requeued.status == "queued" and requeued.finished_at is None
