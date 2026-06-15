import os
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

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
    assert sorted(all_ids) == list(range(1, 51))      # every job claimed once
    assert len(all_ids) == len(set(all_ids))           # no double-claim
