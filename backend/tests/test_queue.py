import threading
import time
from sqlalchemy import text
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base
from framewise.contracts.enums import JobType
from framewise.jobs import queue as q


def _setup(tmp_db_url):
    eng = make_engine(tmp_db_url)
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def test_enqueue_and_claim(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {"echo": "hi"}, priority=10)
        s.commit()
    with eng.connect() as conn:
        job = q.claim_next(conn, worker_id="w1", lease_seconds=60)
        assert job is not None and job["type"] == "noop"
        assert job["payload"] == {"echo": "hi"}
        assert q.claim_next(conn, worker_id="w1", lease_seconds=60) is None


def test_priority_orders_claims(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {"echo": "low"}, priority=100)
        q.enqueue(s, JobType.NOOP, {"echo": "high"}, priority=1)
        s.commit()
    with eng.connect() as conn:
        first = q.claim_next(conn, "w1", 60)
        assert first["payload"]["echo"] == "high"  # lower priority number first


def test_no_double_claim_under_concurrency(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        for _ in range(20):
            q.enqueue(s, JobType.NOOP, {"echo": "x"})
        s.commit()
    claimed: list[int] = []
    lock = threading.Lock()

    def worker(wid):
        with eng.connect() as conn:
            while True:
                job = q.claim_next(conn, worker_id=wid, lease_seconds=60)
                if job is None:
                    return
                with lock:
                    claimed.append(job["id"])
                time.sleep(0.001)

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(8)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert sorted(claimed) == list(range(1, 21))  # each claimed exactly once


def test_fail_requeues_until_max_then_fails(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {})  # max_attempts default 3
        s.commit()
    with eng.connect() as conn:
        for _ in range(3):
            job = q.claim_next(conn, "w1", 60)
            assert job is not None
            q.fail(conn, job["id"], "boom")
        # after 3 attempts, status should be 'failed' and no longer claimable
        assert q.claim_next(conn, "w1", 60) is None
        status = conn.execute(text("SELECT status FROM jobs LIMIT 1")).scalar()
    assert status == "failed"


def test_retry_failed_requeues_terminal_failures(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {})  # max_attempts default 3
        s.commit()
    with eng.connect() as conn:
        for _ in range(3):  # drive it to terminal 'failed'
            job = q.claim_next(conn, "w1", 60)
            q.fail(conn, job["id"], "boom")
        assert q.claim_next(conn, "w1", 60) is None  # not claimable while failed

        n = q.retry_failed(conn)
        assert n == 1

        # claimable again, with the attempts budget reset
        again = q.claim_next(conn, "w1", 60)
        assert again is not None and again["attempts"] == 1
        # nothing left to retry once none are failed
        assert q.retry_failed(conn) == 0


def test_reclaim_orphans(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {})
        s.commit()
    with eng.connect() as conn:
        job = q.claim_next(conn, worker_id="dead", lease_seconds=-1)  # already expired
        assert job is not None
        n = q.reclaim_orphans(conn)
        assert n == 1
        again = q.claim_next(conn, worker_id="w2", lease_seconds=60)
        assert again is not None and again["attempts"] == 2


def test_reclaim_own_worker_jobs_regardless_of_lease(tmp_db_url):
    """A worker's own startup reclaim frees jobs still 'running' under its id even
    with a valid lease (the previous process is gone), while the periodic
    (worker_id-less) reclaim leaves a still-leased job untouched."""
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {})
        s.commit()
    with eng.connect() as conn:
        job = q.claim_next(conn, worker_id="w1", lease_seconds=9999)  # long valid lease
        assert job is not None
        # periodic reclaim (no worker id) must NOT touch a still-leased live job
        assert q.reclaim_orphans(conn) == 0
        # w1 restarting reclaims its OWN still-running job regardless of lease
        assert q.reclaim_orphans(conn, worker_id="w1") == 1
        # ...and another worker can now claim it
        assert q.claim_next(conn, worker_id="w2", lease_seconds=60) is not None


def test_renew_lease_extends_lease_until(tmp_db_url):
    """renew_lease must update lease_until into the future and the new value
    must be immediately visible on a second connection (self-commit)."""
    from datetime import datetime, timezone
    from sqlalchemy import text as _text
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {})
        s.commit()
    with eng.connect() as conn:
        # Claim the job with a very short (already-elapsed) lease
        job = q.claim_next(conn, worker_id="w1", lease_seconds=-1)
        assert job is not None
        job_id = job["id"]

        # Record the original (past) lease_until
        orig = conn.execute(
            _text("SELECT lease_until FROM jobs WHERE id=:i"), {"i": job_id}
        ).scalar()
        assert orig is not None

        # Renew to a fresh 1200-second lease
        q.renew_lease(conn, job_id, lease_seconds=1200)

        # Verify via a SEPARATE connection that the new lease is already committed
    with eng.connect() as conn2:
        new_lease = conn2.execute(
            _text("SELECT lease_until FROM jobs WHERE id=:i"), {"i": job_id}
        ).scalar()
        assert new_lease is not None
        # The new lease_until must be strictly after now
        new_dt = datetime.fromisoformat(new_lease).replace(tzinfo=timezone.utc)
        assert new_dt > datetime.now(timezone.utc), (
            f"Expected lease_until in future, got {new_dt}"
        )
        # And it must be strictly later than the original expired lease
        orig_dt = datetime.fromisoformat(orig).replace(tzinfo=timezone.utc)
        assert new_dt > orig_dt, (
            f"Expected new_lease > orig_lease, but {new_dt} <= {orig_dt}"
        )


def test_renew_lease_noop_when_job_id_none(tmp_db_url):
    """renew_lease(conn, None) must be a no-op (no exception, no DB change)."""
    eng, Session = _setup(tmp_db_url)
    with eng.connect() as conn:
        q.renew_lease(conn, None)  # must not raise
