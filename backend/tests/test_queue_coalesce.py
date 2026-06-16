from sqlalchemy import text
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base
from framewise.jobs import queue as q
from framewise.contracts.enums import JobType


def _session(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path}/db.sqlite"); Base.metadata.create_all(eng)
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
