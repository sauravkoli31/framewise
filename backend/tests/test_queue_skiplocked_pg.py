import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base
from framewise.jobs import queue as q
from framewise.contracts.enums import JobType

PG = os.environ.get("FRAMEWISE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not PG, reason="no FRAMEWISE_TEST_DATABASE_URL (Postgres)")


@pytest.fixture()
def pg_engine():
    eng = make_engine(PG)
    # clean slate for this test's tables
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


def test_concurrent_claims_are_disjoint_under_skip_locked(pg_engine):
    # enqueue 50 NOOP jobs
    Session = make_session_factory(pg_engine)
    with Session() as s:
        for _ in range(50):
            q.enqueue(s, JobType.NOOP, {})
        s.commit()

    def drain(worker_id):
        claimed = []
        with pg_engine.connect() as conn:
            while True:
                job = q.claim_next(conn, worker_id=worker_id, lease_seconds=600)
                if job is None:
                    break
                claimed.append(job["id"])
        return claimed

    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(drain, [f"w{i}" for i in range(4)]))

    all_ids = [i for r in results for i in r]
    assert len(all_ids) == 50                  # every enqueued job was claimed
    assert len(all_ids) == len(set(all_ids))   # exactly once — no double-claim under SKIP LOCKED


def test_full_queue_lifecycle_on_postgres(pg_engine):
    # Every queue op must run on Postgres, not just claim_next. This guards the
    # raw-SQL timestamp/param hazards that SQLite tolerates but PG does not:
    #   - reclaim_orphans periodic call (NULL :wid -> AmbiguousParameter)
    #   - fail()'s `finished_at = CASE WHEN ... THEN :ts` (text->timestamp in CASE)
    Session = make_session_factory(pg_engine)
    with Session() as s:
        for _ in range(4):
            q.enqueue(s, JobType.NOOP, {})
        s.commit()
    with pg_engine.connect() as c:
        j1 = q.claim_next(c, "w1", 600); assert j1 is not None
        assert q.reclaim_orphans(c, worker_id="w1") == 1   # own-worker reclaim clause
        assert q.reclaim_orphans(c) == 0                    # periodic call, no NULL-param crash
        j2 = q.claim_next(c, "w2", 600); q.complete(c, j2["id"])
        j3 = q.claim_next(c, "w3", 600); q.fail(c, j3["id"], "boom")
        j4 = q.claim_next(c, "w4", 600); q.release(c, j4["id"])
    # reaching here means no DatatypeMismatch / AmbiguousParameter was raised
