"""Tests for upsert_video short-circuit: skip content_hash when file is unchanged."""
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select

from framewise.db.models import Base, Source, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.sources.rescan import upsert_video


def _session(tmp_db_url: str):
    eng = make_engine(tmp_db_url)
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _make_source(s, tmp_path) -> Source:
    src = Source(label="x", root_path=str(tmp_path))
    s.add(src)
    s.flush()
    return src


# ---------------------------------------------------------------------------
# (a) skip-rehash: same path + matching size + matching mtime → no hash call
# ---------------------------------------------------------------------------

def test_skip_hash_when_unchanged(tmp_db_url, tmp_path):
    f = tmp_path / "vid.mp4"
    f.write_bytes(b"data" * 256)
    st = f.stat()
    fs_mod = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)

    Session = _session(tmp_db_url)
    with Session() as s:
        src = _make_source(s, tmp_path)
        # Insert the row directly with matching size + fs_modified
        v = Video(
            source_id=src.id,
            abs_path=str(f),
            content_hash="deadbeef" * 4,
            filename=f.name,
            status="ready",
            size=st.st_size,
            fs_modified=fs_mod,
        )
        s.add(v)
        s.flush()

        call_count = {"n": 0}

        def _no_hash(path):
            call_count["n"] += 1
            raise AssertionError("content_hash should not be called for unchanged file")

        with patch("framewise.sources.rescan.content_hash", side_effect=_no_hash):
            result, created = upsert_video(s, src.id, f)

        assert created is False
        assert result.id == v.id
        assert call_count["n"] == 0, "content_hash was called unexpectedly"


# ---------------------------------------------------------------------------
# (b) changed file (different size) → content_hash IS called; row updated
# ---------------------------------------------------------------------------

def test_rehash_when_size_changed(tmp_db_url, tmp_path):
    f = tmp_path / "vid.mp4"
    f.write_bytes(b"original-content" * 50)
    st_old = f.stat()
    fs_mod_old = datetime.fromtimestamp(st_old.st_mtime, tz=timezone.utc)

    Session = _session(tmp_db_url)
    with Session() as s:
        src = _make_source(s, tmp_path)
        # Store a row with the OLD size (mismatched with real file that will be bigger)
        v = Video(
            source_id=src.id,
            abs_path=str(f),
            content_hash="aabbccdd" * 4,
            filename=f.name,
            status="ready",
            size=st_old.st_size - 1,  # deliberately wrong size
            fs_modified=fs_mod_old,
        )
        s.add(v)
        s.flush()

        hash_called = {"n": 0}
        real_content_hash_value = "cafebabe" * 4

        def _fake_hash(path):
            hash_called["n"] += 1
            return real_content_hash_value

        with patch("framewise.sources.rescan.content_hash", side_effect=_fake_hash):
            result, created = upsert_video(s, src.id, f)

        assert hash_called["n"] == 1, "content_hash should have been called"
        # The hash changed → no existing row matches → new row inserted
        assert created is True
        st_now = f.stat()
        assert result.size == st_now.st_size
        assert result.fs_modified is not None


def test_rehash_when_mtime_shifted(tmp_db_url, tmp_path):
    f = tmp_path / "vid.mp4"
    f.write_bytes(b"same-bytes" * 50)
    st = f.stat()
    # Store mtime that is 10 s in the past (beyond the 2-s tolerance)
    stale_mtime = datetime.fromtimestamp(st.st_mtime - 10, tz=timezone.utc)

    Session = _session(tmp_db_url)
    with Session() as s:
        src = _make_source(s, tmp_path)
        v = Video(
            source_id=src.id,
            abs_path=str(f),
            content_hash="stale0000" * 3 + "00000000",
            filename=f.name,
            status="ready",
            size=st.st_size,
            fs_modified=stale_mtime,
        )
        s.add(v)
        s.flush()

        hash_called = {"n": 0}

        def _fake_hash(path):
            hash_called["n"] += 1
            return v.content_hash  # same content → existing row updated

        with patch("framewise.sources.rescan.content_hash", side_effect=_fake_hash):
            result, created = upsert_video(s, src.id, f)

        assert hash_called["n"] == 1, "content_hash should have been called"
        assert created is False
        assert result.id == v.id


# ---------------------------------------------------------------------------
# (c) new file → hashed, inserted, size + fs_modified populated
# ---------------------------------------------------------------------------

def test_new_file_hashed_and_persisted(tmp_db_url, tmp_path):
    f = tmp_path / "new.mp4"
    f.write_bytes(b"fresh" * 200)

    Session = _session(tmp_db_url)
    with Session() as s:
        src = _make_source(s, tmp_path)

        hash_called = {"n": 0}
        expected_hash = "11223344" * 4

        def _fake_hash(path):
            hash_called["n"] += 1
            return expected_hash

        with patch("framewise.sources.rescan.content_hash", side_effect=_fake_hash):
            result, created = upsert_video(s, src.id, f)

        assert created is True
        assert hash_called["n"] == 1
        assert result.content_hash == expected_hash
        st = f.stat()
        assert result.size == st.st_size
        assert result.fs_modified is not None
        # fs_modified should be tz-aware UTC (matching PROBE convention)
        assert result.fs_modified.tzinfo is not None


# ---------------------------------------------------------------------------
# (d) move: existing video at DIFFERENT abs_path, same content → hash match,
#     abs_path updated, created=False
# ---------------------------------------------------------------------------

def test_move_detected_by_content_hash(tmp_db_url, tmp_path):
    original = tmp_path / "original.mp4"
    original.write_bytes(b"moved-content" * 100)

    Session = _session(tmp_db_url)
    with Session() as s:
        src = _make_source(s, tmp_path)
        # Insert row at original path
        v_orig, _ = upsert_video(s, src.id, original)
        orig_id = v_orig.id
        orig_hash = v_orig.content_hash
        s.flush()

        # "Move" the file: rename on disk, leave DB at old path
        moved = tmp_path / "moved.mp4"
        original.rename(moved)

        hash_called = {"n": 0}

        def _fake_hash(path):
            hash_called["n"] += 1
            return orig_hash  # same content

        with patch("framewise.sources.rescan.content_hash", side_effect=_fake_hash):
            result, created = upsert_video(s, src.id, moved)

        assert created is False
        assert result.id == orig_id
        assert result.abs_path == str(moved)
        assert result.filename == "moved.mp4"
        assert hash_called["n"] == 1, "content_hash should be called (new path, no size/mtime match)"


# ---------------------------------------------------------------------------
# Regression: deleted row at same path should NOT be short-circuited
# ---------------------------------------------------------------------------

def test_deleted_video_at_same_path_not_short_circuited(tmp_db_url, tmp_path):
    f = tmp_path / "vid.mp4"
    f.write_bytes(b"content" * 100)
    st = f.stat()
    fs_mod = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)

    Session = _session(tmp_db_url)
    with Session() as s:
        src = _make_source(s, tmp_path)
        v = Video(
            source_id=src.id,
            abs_path=str(f),
            content_hash="dd" * 16,
            filename=f.name,
            status="ready",
            size=st.st_size,
            fs_modified=fs_mod,
            deleted=True,  # tombstoned
        )
        s.add(v)
        s.flush()

        hash_called = {"n": 0}

        def _fake_hash(path):
            hash_called["n"] += 1
            return v.content_hash

        with patch("framewise.sources.rescan.content_hash", side_effect=_fake_hash):
            result, created = upsert_video(s, src.id, f)

        # deleted row → should NOT short-circuit; hash should be called
        assert hash_called["n"] == 1
        # existing row matched by hash, un-tombstoned
        assert result.id == v.id
        assert result.deleted is False
        assert created is False
