import os
from framewise.contracts.enums import JobType
from framewise.db.models import Base
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.inference import RemoteUnavailable
from framewise.jobs import queue as q
from framewise.worker import loop
from framewise.worker.health import RemoteHealth
from framewise.jobs.registry import HANDLERS


def _engine(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return eng


def test_remote_unavailable_releases_and_flips_health(tmp_path, monkeypatch):
    # Temporarily map the NOOP handler to one that raises RemoteUnavailable
    # (monkeypatch.setitem restores the real handler after the test — no
    # permanent registry pollution).
    def _boom(payload, ctx):
        raise RemoteUnavailable("gpu down")

    monkeypatch.setitem(HANDLERS, JobType.NOOP, _boom)

    eng = _engine(tmp_path)
    with make_session_factory(eng)() as s:
        q.enqueue(s, JobType.NOOP, {"echo": "x"})
        s.commit()
    health = RemoteHealth(healthy=True)
    with eng.connect() as conn:
        assert loop.run_once(conn, "w1", health=health) is True
    # job released (back to queued, attempts undone), health flipped unhealthy
    health2 = RemoteHealth(healthy=True)
    with eng.connect() as conn:
        again = q.claim_next(conn, "w1", 60)
        assert again is not None and again["attempts"] == 1  # released → re-claimable
    assert health.healthy is False and health.last_error == "gpu down"
