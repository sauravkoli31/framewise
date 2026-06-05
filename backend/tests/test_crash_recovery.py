from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base
from framewise.contracts.enums import JobType
from framewise.jobs import queue as q


def test_reclaim_on_start_after_simulated_crash(tmp_db_url):
    """A job left 'running' with an expired lease (worker killed mid-job) must be
    reclaimed on the next worker start and become claimable again."""
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {}); s.commit()
    # worker claims, then "crashes" (lease already expired, never completed)
    with eng.connect() as conn:
        claimed = q.claim_next(conn, "victim", lease_seconds=-5)
        assert claimed is not None
    # "restart": reclaim-on-start then re-claim
    with eng.connect() as conn:
        assert q.reclaim_orphans(conn) == 1
        again = q.claim_next(conn, "fresh", lease_seconds=60)
        assert again is not None


def test_alive_worker_lease_not_reclaimed(tmp_db_url):
    """A job with a still-valid lease (worker alive mid-job) must NOT be reclaimed."""
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {}); s.commit()
    with eng.connect() as conn:
        claimed = q.claim_next(conn, "alive", lease_seconds=120)  # valid lease
        assert claimed is not None
        assert q.reclaim_orphans(conn) == 0  # nothing reclaimed
