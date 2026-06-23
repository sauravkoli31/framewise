from datetime import datetime, timezone

from sqlalchemy import select

from framewise.db.models import Base, Source
from framewise.db.session import make_engine, make_session_factory


def test_source_op_columns_default_none_and_status_idle(tmp_db_url):
    """A freshly created Source defaults status='idle' and leaves the three
    new op columns NULL — the state engine populates them on claim."""
    eng = make_engine(tmp_db_url)
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="movies", root_path="/media/movies", type="local")
        s.add(src)
        s.commit()
    with Session() as s:
        got = s.scalar(select(Source).where(Source.label == "movies"))
        assert got.status == "idle"
        assert got.op_worker_id is None
        assert got.op_lease_until is None
        assert got.op_job_id is None


def test_source_op_columns_are_settable(tmp_db_url):
    """The op columns round-trip a worker id, a lease deadline, and a job id."""
    eng = make_engine(tmp_db_url)
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    lease = datetime(2026, 6, 20, 12, 0, 0, tzinfo=timezone.utc)
    with Session() as s:
        src = Source(label="movies", root_path="/media/movies", type="local",
                     status="rebuild_purging", op_worker_id="worker-7",
                     op_lease_until=lease, op_job_id=42)
        s.add(src)
        s.commit()
        sid = src.id
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == "rebuild_purging"
        assert got.op_worker_id == "worker-7"
        assert got.op_lease_until is not None
        assert got.op_job_id == 42
