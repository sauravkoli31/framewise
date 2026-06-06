import subprocess, sys
from pathlib import Path
from sqlalchemy import create_engine, inspect

BACKEND = Path(__file__).resolve().parents[1]


def test_job_logs_migration(tmp_path):
    db = tmp_path / "m.db"
    subprocess.run([sys.executable, "-m", "alembic", "-x", f"url=sqlite:///{db}", "upgrade", "head"],
                   cwd=BACKEND, check=True)
    insp = inspect(create_engine(f"sqlite:///{db}"))
    assert "job_logs" in insp.get_table_names()
    cols = {c["name"] for c in insp.get_columns("job_logs")}
    assert {"id", "job_id", "video_id", "kind", "level", "message", "created_at"} <= cols


from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, Job
from framewise.jobs.logs import log_event, build_activity_snapshot


def _setup(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'a.db'}"); Base.metadata.create_all(eng)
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
