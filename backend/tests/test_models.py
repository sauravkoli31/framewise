from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video


def test_schema_creates_and_roundtrips(tmp_db_url):
    eng = make_engine(tmp_db_url)
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="movies", root_path="/media/movies", type="local")
        s.add(src)
        s.flush()
        v = Video(source_id=src.id, abs_path="/media/movies/a.mp4",
                  content_hash="deadbeef", filename="a.mp4", status="pending")
        s.add(v)
        s.commit()
    with Session() as s:
        got = s.scalar(select(Video).where(Video.filename == "a.mp4"))
        assert got.status == "pending"
        assert got.content_hash == "deadbeef"
        assert got.deleted is False
