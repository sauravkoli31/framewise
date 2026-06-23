"""Core upsert_video / tombstone_missing tests for path-based identity.

These tests replaced the old hash-based deduplication tests now that the
scanner is path-based (reads zero file bytes; real hash deferred to HASH_VIDEO).
"""
from pathlib import Path
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video
from framewise.contracts.identity import path_signature
from framewise.sources.rescan import upsert_video, tombstone_missing


def _session(tmp_db_url):
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_upsert_inserts_new_path_then_unchanged_returns_false(tmp_db_url, tmp_path):
    """First call for a new path inserts a Video (created=True);
    second call for the same path with matching mtime returns (same row, False)."""
    f = tmp_path / "a.mp4"; f.write_bytes(b"video-bytes" * 100)
    Session = _session(tmp_db_url)
    with Session() as s:
        src = Source(label="x", root_path=str(tmp_path)); s.add(src); s.flush()
        v1, needs1 = upsert_video(s, src.id, f)
        assert needs1 is True and v1.status == "pending"
        v2, needs2 = upsert_video(s, src.id, f)   # same path + matching mtime → unchanged
        assert needs2 is False and v2.id == v1.id


def test_upsert_path_based_move_creates_new_row(tmp_db_url, tmp_path):
    """Under path-based identity, a renamed file = old path tombstoned + new row.
    This is intentional: move detection requires the real content hash (HASH_VIDEO)
    which is deferred. The scan just sees two different paths."""
    f = tmp_path / "a.mp4"; f.write_bytes(b"same-content" * 100)
    Session = _session(tmp_db_url)
    with Session() as s:
        src = Source(label="x", root_path=str(tmp_path)); s.add(src); s.flush()
        v1, _ = upsert_video(s, src.id, f)
        orig_id = v1.id
        s.flush()

        moved = tmp_path / "renamed.mp4"; f.rename(moved)
        v2, needs = upsert_video(s, src.id, moved)
        # New path → new row (path-based identity does not detect content matches)
        assert needs is True
        assert v2.id != orig_id
        assert v2.abs_path == str(moved) and v2.filename == "renamed.mp4"


def test_tombstone_marks_videos_by_abs_path(tmp_db_url, tmp_path):
    """tombstone_missing tombstones by abs_path (not content_hash)."""
    f = tmp_path / "a.mp4"; f.write_bytes(b"bytes" * 100)
    Session = _session(tmp_db_url)
    with Session() as s:
        src = Source(label="x", root_path=str(tmp_path)); s.add(src); s.flush()
        v, _ = upsert_video(s, src.id, f); s.flush()
        v_id = v.id
        seen_paths = {str(f)}
        n = tombstone_missing(s, src.id, seen_paths)
        assert n == 0 and v.deleted is False           # still present
        n2 = tombstone_missing(s, src.id, set())        # nothing seen -> gone
        assert n2 == 1
        s.commit()
        got = s.scalar(select(Video).where(Video.id == v_id))
        assert got.deleted is True
