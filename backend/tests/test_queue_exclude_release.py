import os
from framewise.contracts.enums import JobType
from framewise.db.models import Base
from framewise.db.session import make_engine, make_session_factory
from framewise.jobs import queue as q


def _engine(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return eng


def test_claim_excludes_types(tmp_path):
    eng = _engine(tmp_path)
    Session = make_session_factory(eng)
    with Session() as s:
        q.enqueue(s, JobType.DETECT_FACES, {"video_id": 1}, priority=10)
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": 1}, priority=20)
        s.commit()
    with eng.connect() as conn:
        job = q.claim_next(conn, "w1", 60, exclude_types={JobType.DETECT_FACES})
        assert job is not None and job["type"] == JobType.SCAN_SOURCE.value


def test_release_requeues_and_undoes_attempt(tmp_path):
    eng = _engine(tmp_path)
    Session = make_session_factory(eng)
    with Session() as s:
        q.enqueue(s, JobType.DETECT_FACES, {"video_id": 1})
        s.commit()
    with eng.connect() as conn:
        job = q.claim_next(conn, "w1", 60)
        assert job["attempts"] == 1
        q.release(conn, job["id"])
        again = q.claim_next(conn, "w1", 60)
        assert again is not None and again["id"] == job["id"]
        assert again["attempts"] == 1  # release decremented, claim re-incremented
