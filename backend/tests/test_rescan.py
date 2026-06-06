from pathlib import Path
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video
from framewise.sources.rescan import upsert_video, tombstone_missing


def _session(tmp_db_url):
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_upsert_inserts_then_dedupes_by_hash(tmp_db_url, tmp_path):
    f = tmp_path / "a.mp4"; f.write_bytes(b"video-bytes" * 100)
    Session = _session(tmp_db_url)
    with Session() as s:
        src = Source(label="x", root_path=str(tmp_path)); s.add(src); s.flush()
        v1, created1 = upsert_video(s, src.id, f)
        assert created1 is True and v1.status == "pending"
        v2, created2 = upsert_video(s, src.id, f)   # same content -> same row
        assert created2 is False and v2.id == v1.id


def test_upsert_detects_move_updates_path(tmp_db_url, tmp_path):
    f = tmp_path / "a.mp4"; f.write_bytes(b"same-content" * 100)
    Session = _session(tmp_db_url)
    with Session() as s:
        src = Source(label="x", root_path=str(tmp_path)); s.add(src); s.flush()
        v1, _ = upsert_video(s, src.id, f)
        moved = tmp_path / "renamed.mp4"; f.rename(moved)
        v2, created = upsert_video(s, src.id, moved)
        assert created is False and v2.id == v1.id
        assert v2.abs_path == str(moved) and v2.filename == "renamed.mp4"


def test_tombstone_marks_videos_whose_files_are_gone(tmp_db_url, tmp_path):
    f = tmp_path / "a.mp4"; f.write_bytes(b"bytes" * 100)
    Session = _session(tmp_db_url)
    with Session() as s:
        src = Source(label="x", root_path=str(tmp_path)); s.add(src); s.flush()
        v, _ = upsert_video(s, src.id, f); s.flush()
        seen_hashes = {v.content_hash}
        n = tombstone_missing(s, src.id, seen_hashes)
        assert n == 0 and v.deleted is False           # still present
        n2 = tombstone_missing(s, src.id, set())        # nothing seen -> gone
        assert n2 == 1
        got = s.scalar(select(Video).where(Video.id == v.id))
        assert got.deleted is True
