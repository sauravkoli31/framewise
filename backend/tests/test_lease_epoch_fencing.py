"""lease_epoch fencing on terminal queue writes.

claim_next mints a fresh lease_epoch per claim; complete/fail/release fence
their UPDATE on it (plus worker_id) so a reclaimed job's STALE worker cannot
clobber the live claim's state (reachable in multi-worker Postgres mode). A
stale write matches 0 rows and is ignored. Calls without epoch/worker keep the
legacy unfenced behavior for direct callers.
"""
from sqlalchemy import text

from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base
from framewise.contracts.enums import JobType
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
from framewise.worker.registry import HANDLERS, register


def _setup(tmp_db_url):
    eng = make_engine(tmp_db_url)
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def _row(conn, job_id):
    return conn.execute(
        text("SELECT status, attempts, error, worker_id FROM jobs WHERE id=:i"),
        {"i": job_id}).fetchone()


def _stale_and_live(eng, Session):
    """Enqueue one NOOP, claim it with an expired lease (epoch 1), reclaim it,
    re-claim it live (epoch 2). Returns (conn, stale_claim, live_claim)."""
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {})
        s.commit()
    conn = eng.connect()
    stale = q.claim_next(conn, worker_id="victim", lease_seconds=-5)
    assert stale is not None
    assert q.reclaim_orphans(conn) == 1
    live = q.claim_next(conn, worker_id="fresh", lease_seconds=600)
    assert live is not None and live["lease_epoch"] == stale["lease_epoch"] + 1
    return conn, stale, live


def test_stale_complete_is_ignored(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    conn, stale, live = _stale_and_live(eng, Session)
    with conn:
        q.complete(conn, stale["id"], lease_epoch=stale["lease_epoch"],
                   worker_id="victim")
        row = _row(conn, stale["id"])
        assert row.status == "running", "stale complete must not clobber the live claim"
        # the live claim's terminal write still lands
        q.complete(conn, live["id"], lease_epoch=live["lease_epoch"],
                   worker_id="fresh")
        assert _row(conn, live["id"]).status == "done"


def test_stale_fail_is_ignored(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    conn, stale, live = _stale_and_live(eng, Session)
    with conn:
        q.fail(conn, stale["id"], "stale boom", lease_epoch=stale["lease_epoch"],
               worker_id="victim")
        row = _row(conn, stale["id"])
        assert row.status == "running" and row.error is None, (
            "stale fail must not requeue/poison the live claim")


def test_stale_release_is_ignored(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    conn, stale, live = _stale_and_live(eng, Session)
    with conn:
        q.release(conn, stale["id"], lease_epoch=stale["lease_epoch"],
                  worker_id="victim")
        row = _row(conn, stale["id"])
        assert row.status == "running", "stale release must not unclaim the live claim"
        assert row.attempts == 2, "stale release must not refund the live claim's attempt"


def test_fenced_writes_land_on_the_live_claim(tmp_db_url):
    """The happy path: the claim's own epoch+worker always match."""
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {})
        q.enqueue(s, JobType.NOOP, {})
        s.commit()
    with eng.connect() as conn:
        j1 = q.claim_next(conn, "w1", 600)
        q.fail(conn, j1["id"], "boom", lease_epoch=j1["lease_epoch"], worker_id="w1")
        assert _row(conn, j1["id"]).status == "queued"  # attempts < max -> requeued
        j2 = q.claim_next(conn, "w1", 600)  # re-claims j1 (attempts -> 2)
        q.release(conn, j2["id"], lease_epoch=j2["lease_epoch"], worker_id="w1")
        assert _row(conn, j2["id"]).status == "queued"
        assert _row(conn, j2["id"]).attempts == 1  # release refunds the claim's attempt


def test_unfenced_calls_keep_legacy_behavior(tmp_db_url):
    """Direct callers that never claimed (tests/admin paths) pass no fence."""
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {})
        s.commit()
    with eng.connect() as conn:
        job = q.claim_next(conn, "w1", 600)
        q.complete(conn, job["id"])  # no epoch/worker — still lands
        assert _row(conn, job["id"]).status == "done"


def test_run_once_threads_the_fence(tmp_db_url):
    """run_once passes the claim's epoch+worker through to complete."""
    eng, Session = _setup(tmp_db_url)

    # Register per-test (other tests pop NOOP from the shared registry).
    @register(JobType.NOOP)
    def _noop(payload, ctx):
        pass

    try:
        with Session() as s:
            q.enqueue(s, JobType.NOOP, {})
            s.commit()
        with eng.connect() as conn:
            assert run_once(conn, worker_id="w1") is True
            status = conn.execute(text("SELECT status FROM jobs LIMIT 1")).scalar()
            assert status == "done"
    finally:
        HANDLERS.pop(JobType.NOOP, None)
