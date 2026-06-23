"""Tests for path-based upsert_video: no file bytes read, mtime-only change detection.

The old "skip-rehash" test file has been updated to reflect the path-based redesign:
- No content_hash call in rescan; HASH_VIDEO is the deferred real hash job.
- Change detection is mtime-only (NOT size) because PROBE stores ffprobe's file
  size which differs from st.st_size, so comparing size would falsely flag every
  existing video as changed on rescan.
- A new file gets path_signature as a placeholder content_hash.
- An unchanged file (mtime within tolerance) returns (cur, False) — no re-process.
"""
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from framewise.contracts.identity import path_signature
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
# (a) unchanged: same path + matching mtime → (cur, False) — NO reprocessing,
#     real content_hash preserved. This is the critical path for scan safety.
# ---------------------------------------------------------------------------

def test_skip_reprocess_when_unchanged(tmp_db_url, tmp_path):
    """Existing video with matching mtime: (cur, False), real hash preserved,
    status untouched. No file bytes are read."""
    f = tmp_path / "vid.mp4"
    f.write_bytes(b"data" * 256)
    st = f.stat()
    fs_mod = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)

    Session = _session(tmp_db_url)
    with Session() as s:
        src = _make_source(s, tmp_path)
        # Insert row with matching size + fs_modified + real hash
        v = Video(
            source_id=src.id,
            abs_path=str(f),
            content_hash="deadbeef" * 4,   # a real hash from a prior HASH_VIDEO run
            filename=f.name,
            status="ready",
            size=st.st_size,
            fs_modified=fs_mod,
        )
        s.add(v)
        s.flush()
        orig_id = v.id
        orig_hash = v.content_hash

        result, needs = upsert_video(s, src.id, f)

    assert needs is False, "unchanged file must not need processing"
    assert result.id == orig_id
    assert result.content_hash == orig_hash, "real content_hash must be preserved"
    assert result.status == "ready", "status must not regress"


# ---------------------------------------------------------------------------
# (b) size mismatch alone must NOT trigger reprocessing (mtime-only check)
#     Because PROBE stores ffprobe size ≠ st.st_size; comparing size would
#     falsely re-process the entire existing library on every scan.
# ---------------------------------------------------------------------------

def test_size_mismatch_alone_does_not_trigger_reprocessing(tmp_db_url, tmp_path):
    """A row whose stored size differs from st.st_size but whose mtime matches
    must NOT be treated as changed. This prevents false re-processing caused by
    PROBE storing ffprobe's size (which may differ from st.st_size)."""
    f = tmp_path / "vid.mp4"
    f.write_bytes(b"original-content" * 50)
    st = f.stat()
    fs_mod = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)

    Session = _session(tmp_db_url)
    with Session() as s:
        src = _make_source(s, tmp_path)
        # Store a row with a deliberately different size but the SAME mtime.
        v = Video(
            source_id=src.id,
            abs_path=str(f),
            content_hash="aabbccdd" * 4,
            filename=f.name,
            status="ready",
            size=st.st_size + 42,   # ffprobe vs stat discrepancy
            fs_modified=fs_mod,     # mtime matches → NOT changed
        )
        s.add(v)
        s.flush()
        orig_id = v.id
        orig_hash = v.content_hash

        result, needs = upsert_video(s, src.id, f)

    assert needs is False, "size mismatch alone (mtime matches) must NOT reprocess"
    assert result.id == orig_id
    assert result.content_hash == orig_hash


# ---------------------------------------------------------------------------
# (c) mtime shifted > tolerance → (cur, True), status=pending, same video_id.
#     content_hash is left as-is; HASH_VIDEO will recompute the real hash.
# ---------------------------------------------------------------------------

def test_reprocess_when_mtime_shifted(tmp_db_url, tmp_path):
    """Stale mtime (>2s off): (cur, True), status=pending, same video_id.
    content_hash left as-is for HASH_VIDEO to update."""
    f = tmp_path / "vid.mp4"
    f.write_bytes(b"same-bytes" * 50)
    st = f.stat()
    # Store mtime 10 s in the past (beyond the 2-s tolerance)
    stale_mtime = datetime.fromtimestamp(st.st_mtime - 10, tz=timezone.utc)

    Session = _session(tmp_db_url)
    with Session() as s:
        src = _make_source(s, tmp_path)
        v = Video(
            source_id=src.id,
            abs_path=str(f),
            content_hash="stale0000" * 2,
            filename=f.name,
            status="ready",
            size=st.st_size,
            fs_modified=stale_mtime,
        )
        s.add(v)
        s.flush()
        orig_id = v.id

        result, needs = upsert_video(s, src.id, f)

    assert needs is True, "shifted mtime must trigger reprocessing"
    assert result.id == orig_id, "same row (not a new video)"
    assert result.status == "pending", "status reset to pending"


# ---------------------------------------------------------------------------
# (d) new file: path_signature placeholder hash, size + fs_modified set
# ---------------------------------------------------------------------------

def test_new_file_gets_path_signature_and_stats(tmp_db_url, tmp_path):
    """Brand-new path: Video inserted with path_signature placeholder hash,
    fs_modified tz-aware UTC, size from stat. No file bytes read."""
    f = tmp_path / "new.mp4"
    f.write_bytes(b"fresh" * 200)

    Session = _session(tmp_db_url)
    with Session() as s:
        src = _make_source(s, tmp_path)
        result, needs = upsert_video(s, src.id, f)

    assert needs is True
    assert result.content_hash == path_signature(f)
    st = f.stat()
    assert result.size == st.st_size
    assert result.fs_modified is not None
    assert result.fs_modified.tzinfo is not None  # tz-aware UTC


# ---------------------------------------------------------------------------
# (e) move: path-based = tombstone old path + new row (not hash-match move detect)
#     Under the old hash-based design, a move updated abs_path on the SAME row.
#     Under the path-based design, moves are tombstone + new — real hash
#     reconciliation is deferred to HASH_VIDEO.
# ---------------------------------------------------------------------------

def test_path_based_move_is_tombstone_plus_new_row(tmp_db_url, tmp_path):
    """Moving a file: the scanner sees a new path and creates a new row.
    The old path row is handled by tombstone_missing (not here directly)."""
    original = tmp_path / "original.mp4"
    original.write_bytes(b"moved-content" * 100)

    Session = _session(tmp_db_url)
    with Session() as s:
        src = _make_source(s, tmp_path)
        v_orig, _ = upsert_video(s, src.id, original)
        orig_id = v_orig.id
        s.flush()

        moved = tmp_path / "moved.mp4"
        original.rename(moved)

        result, needs = upsert_video(s, src.id, moved)

    assert needs is True, "new path = new video"
    assert result.id != orig_id, "new path creates a new row"
    assert result.abs_path == str(moved)
    assert result.filename == "moved.mp4"
    assert result.content_hash == path_signature(moved)


# ---------------------------------------------------------------------------
# (f) deleted video at same path with matching mtime: un-tombstoned, (cur, False)
# ---------------------------------------------------------------------------

def test_deleted_video_at_same_path_un_tombstoned_when_mtime_matches(tmp_db_url, tmp_path):
    """A tombstoned video at the same path (file came back, mtime matches)
    is un-tombstoned and returned as (cur, False)."""
    f = tmp_db_url  # reuse param name only for the DB path, not the file
    # (use tmp_path for the actual file)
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
            content_hash="realhashrealh000",
            filename=f.name,
            status="ready",
            size=st.st_size,
            fs_modified=fs_mod,
            deleted=True,  # tombstoned
        )
        s.add(v)
        s.flush()
        orig_id = v.id

        result, needs = upsert_video(s, src.id, f)

    # The tombstoned row is found by abs_path, un-tombstoned, mtime matches → (cur, False)
    assert result.id == orig_id
    assert result.deleted is False
    assert needs is False  # mtime matches → no reprocessing needed
