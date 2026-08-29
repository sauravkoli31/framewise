import os
import json

from sqlalchemy import select
from sqlalchemy import text
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Job
from framewise.jobs import queue as q
from framewise.contracts.enums import JobType


def _session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_enqueue_coalesced_skips_when_one_queued(tmp_path):
    Session = _session(tmp_path)
    with Session() as s:
        a = q.enqueue_coalesced(s, JobType.RECLUSTER, {"reason": "v1"}); s.commit()
        b = q.enqueue_coalesced(s, JobType.RECLUSTER, {"reason": "v2"}); s.commit()
        assert a is not None and b is None              # second coalesced away
        n = s.execute(text("SELECT count(*) FROM jobs WHERE type='recluster' AND status='queued'")).scalar()
        assert n == 1


def test_enqueue_coalesced_enqueues_again_once_not_queued(tmp_path):
    Session = _session(tmp_path)
    with Session() as s:
        q.enqueue_coalesced(s, JobType.RECLUSTER, {"reason": "v1"}); s.commit()
        # simulate the queued one moving to running -> a new one is allowed
        s.execute(text("UPDATE jobs SET status='running' WHERE type='recluster'")); s.commit()
        b = q.enqueue_coalesced(s, JobType.RECLUSTER, {"reason": "v2"}); s.commit()
        assert b is not None
        n = s.execute(text("SELECT count(*) FROM jobs WHERE type='recluster' AND status='queued'")).scalar()
        assert n == 1


def _queued_scans_for(s, source_id: int) -> int:
    payloads = s.execute(
        select(Job.payload).where(
            Job.type == JobType.SCAN_SOURCE.value,
            Job.status == "queued",
        )
    ).scalars()
    return sum(json.loads(payload)["source_id"] == source_id for payload in payloads)


def test_source_scoped_coalesce_keeps_distinct_sources(tmp_path):
    """I4: with scope_source_id, a queued SCAN_SOURCE for source A must NOT drop a
    scan request for source B — both must end up queued. The pre-fix global-by-type
    coalesce wrongly collapsed them."""
    Session = _session(tmp_path)
    with Session() as s:
        a = q.enqueue_coalesced(s, JobType.SCAN_SOURCE, {"source_id": 1},
                                priority=5, scope_source_id=1)
        b = q.enqueue_coalesced(s, JobType.SCAN_SOURCE, {"source_id": 2},
                                priority=5, scope_source_id=2)
        s.commit()
        assert a is not None, "source A scan must be enqueued"
        assert b is not None, "source B scan must NOT be coalesced away by source A's"
        assert _queued_scans_for(s, 1) == 1
        assert _queued_scans_for(s, 2) == 1
        total = s.execute(text(
            "SELECT count(*) FROM jobs WHERE type='scan_source' AND status='queued'"
        )).scalar()
        assert total == 2


def test_source_scoped_coalesce_collapses_same_source(tmp_path):
    """I4: a duplicate SCAN_SOURCE request for the SAME source still coalesces to a
    single queued job (per-source de-dup is preserved)."""
    Session = _session(tmp_path)
    with Session() as s:
        a = q.enqueue_coalesced(s, JobType.SCAN_SOURCE, {"source_id": 1},
                                priority=5, scope_source_id=1)
        dup = q.enqueue_coalesced(s, JobType.SCAN_SOURCE, {"source_id": 1},
                                  priority=5, scope_source_id=1)
        s.commit()
        assert a is not None and dup is None, "same-source duplicate must coalesce"
        assert _queued_scans_for(s, 1) == 1
