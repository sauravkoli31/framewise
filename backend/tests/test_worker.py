from sqlalchemy import text
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base
from framewise.contracts.enums import JobType
from framewise.jobs import queue as q
from framewise.worker.registry import register, HANDLERS
from framewise.worker.loop import run_once


def test_run_once_processes_a_job(tmp_db_url):
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    seen = []

    @register(JobType.NOOP)
    def _noop(payload, ctx):
        seen.append(payload["echo"])

    try:
        with Session() as s:
            q.enqueue(s, JobType.NOOP, {"echo": "ran"}); s.commit()
        with eng.connect() as conn:
            processed = run_once(conn, worker_id="w1")
        assert processed is True
        assert seen == ["ran"]
        with eng.connect() as conn:
            status = conn.execute(text("SELECT status FROM jobs LIMIT 1")).scalar()
        assert status == "done"
    finally:
        HANDLERS.pop(JobType.NOOP, None)


def test_missing_handler_fails_the_job(tmp_db_url):
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    HANDLERS.pop(JobType.NOOP, None)  # ensure no handler
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {"echo": "x"}); s.commit()
    with eng.connect() as conn:
        # max_attempts=3 -> run until exhausted
        while run_once(conn, "w1"):
            pass
        status = conn.execute(text("SELECT status FROM jobs LIMIT 1")).scalar()
        err = conn.execute(text("SELECT error FROM jobs LIMIT 1")).scalar()
    assert status == "failed"
    assert "no handler" in (err or "")


def test_empty_queue_returns_false(tmp_db_url):
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    with eng.connect() as conn:
        assert run_once(conn, "w1") is False
