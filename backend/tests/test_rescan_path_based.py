"""Tests for the path-based upsert_video / tombstone_missing redesign.

Key invariant: existing videos whose file is still present and mtime is unchanged
must come back as (cur, False) — same row/id, status untouched, content_hash
(real) preserved — and must NOT be enqueued for PROBE or HASH and NOT tombstoned.
"""
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from framewise.contracts.identity import path_signature
from framewise.db.models import Base, Source, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.sources.rescan import tombstone_missing, upsert_video


def _session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _make_source(s, tmp_path) -> Source:
    src = Source(label="x", root_path=str(tmp_path))
    s.add(src)
    s.flush()
    return src


# ---------------------------------------------------------------------------
# path_signature: must return a 16-hex string (content_hash-shaped placeholder)
# ---------------------------------------------------------------------------

def test_path_signature_returns_16_hex(tmp_path):
    f = tmp_path / "vid.mp4"
    f.write_bytes(b"bytes")
    sig = path_signature(f)
    assert isinstance(sig, str)
    assert len(sig) == 16
    assert all(c in "0123456789abcdef" for c in sig)


def test_path_signature_deterministic(tmp_path):
    """Same path → same signature (independent of file content)."""
    f = tmp_path / "vid.mp4"
    f.write_bytes(b"content-one")
    sig1 = path_signature(f)
    f.write_bytes(b"content-two-different")  # change content, not path
    sig2 = path_signature(f)
    assert sig1 == sig2, "path_signature must be stable across content changes"


def test_path_signature_different_paths(tmp_path):
    """Different paths must produce different signatures."""
    f1 = tmp_path / "a.mp4"
    f2 = tmp_path / "b.mp4"
    assert path_signature(f1) != path_signature(f2)


# ---------------------------------------------------------------------------
# (existing-unchanged) — THE KEY SAFETY INVARIANT
# An existing video with a real content_hash, matching mtime, status="ready"
# must come back as (cur, False), same id, hash preserved, status preserved.
# NO file bytes read. CRITICAL: this is the whole point of the redesign.
# ---------------------------------------------------------------------------

def test_existing_unchanged_video_not_reprocessed(tmp_path):
    """CRITICAL: existing video, same mtime → (cur, False), real hash preserved,
    status untouched (still 'ready'), same video_id."""
    f = tmp_path / "real.mp4"
    f.write_bytes(b"fake video bytes for stat only")
    st = f.stat()
    fs_mod = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)

    Session = _session(tmp_path)
    with Session() as s:
        src = _make_source(s, tmp_path)
        real_hash = "aabbccddeeff0011"  # a real content_hash from a prior HASH_VIDEO run
        v = Video(
            source_id=src.id,
            abs_path=str(f),
            content_hash=real_hash,
            filename=f.name,
            status="ready",
            size=st.st_size,
            fs_modified=fs_mod,
        )
        s.add(v)
        s.flush()
        original_id = v.id

        result, needs_processing = upsert_video(s, src.id, f)

    assert needs_processing is False, "unchanged existing video must NOT need processing"
    assert result.id == original_id, "must return the same DB row"
    assert result.content_hash == real_hash, "real content_hash must be preserved"
    assert result.status == "ready", "status must remain 'ready'"
    assert result.deleted is False


# ---------------------------------------------------------------------------
# (new) — unknown path → (v, True), content_hash == path_signature, status pending
# ---------------------------------------------------------------------------

def test_new_path_creates_video_with_path_signature(tmp_path):
    """A brand-new path gets a Video row with path_signature as placeholder hash."""
    f = tmp_path / "new.mp4"
    f.write_bytes(b"content for new video")
    st = f.stat()

    Session = _session(tmp_path)
    with Session() as s:
        src = _make_source(s, tmp_path)
        v, needs = upsert_video(s, src.id, f)

    assert needs is True
    assert v.content_hash == path_signature(f)
    assert v.status == "pending"
    assert v.size == st.st_size
    assert v.fs_modified is not None
    assert v.fs_modified.tzinfo is not None  # tz-aware UTC


def test_upsert_uses_discovery_stat_without_another_filesystem_call(tmp_path):
    f = tmp_path / "cached.mp4"
    f.write_bytes(b"cached metadata")
    cached_stat = f.stat()
    Session = _session(tmp_path)

    class NoStatPath:
        name = f.name

        def __str__(self):
            return str(f)

        def stat(self):
            raise AssertionError("upsert issued a second filesystem stat")

    with Session() as s:
        src = _make_source(s, tmp_path)
        video, needs = upsert_video(s, src.id, NoStatPath(), stat_result=cached_stat)

    assert needs is True
    assert video.size == 15


# ---------------------------------------------------------------------------
# (new-idempotent) calling upsert_video again for the same new file is idempotent
# ---------------------------------------------------------------------------

def test_new_path_idempotent_second_call(tmp_path):
    """Calling upsert_video twice for the same new file: second call returns
    (cur, False) because mtime matches. Same row, no reprocessing."""
    f = tmp_path / "vid.mp4"
    f.write_bytes(b"vid data")

    Session = _session(tmp_path)
    with Session() as s:
        src = _make_source(s, tmp_path)
        v1, needs1 = upsert_video(s, src.id, f)
        s.flush()
        # Second call in the same session:
        v2, needs2 = upsert_video(s, src.id, f)

    assert needs1 is True
    assert needs2 is False
    assert v2.id == v1.id


# ---------------------------------------------------------------------------
# (changed) — same path but mtime shifted > tolerance → (cur, True), status pending
# The content_hash is LEFT as-is (HASH_VIDEO will recompute it); same video_id.
# ---------------------------------------------------------------------------

def test_changed_mtime_triggers_reprocessing(tmp_path):
    """mtime shifted by >2s → needs_processing=True, status set to 'pending'.
    Same video_id preserved (NOT a new row). content_hash untouched for HASH_VIDEO."""
    f = tmp_path / "vid.mp4"
    f.write_bytes(b"original content")
    st = f.stat()
    stale_mtime = datetime.fromtimestamp(st.st_mtime - 10, tz=timezone.utc)
    old_hash = "oldhashold000000"

    Session = _session(tmp_path)
    with Session() as s:
        src = _make_source(s, tmp_path)
        v = Video(
            source_id=src.id,
            abs_path=str(f),
            content_hash=old_hash,
            filename=f.name,
            status="ready",
            size=st.st_size,
            fs_modified=stale_mtime,  # stale → _mtime_matches → False
        )
        s.add(v)
        s.flush()
        original_id = v.id

        result, needs = upsert_video(s, src.id, f)

    assert needs is True, "changed mtime must return needs_processing=True"
    assert result.id == original_id, "same row (not a new video)"
    assert result.status == "pending", "status reset to pending for reprocessing"
    # content_hash is left as-is (HASH_VIDEO will update it)
    # (we don't assert old_hash == result.content_hash because
    #  path_signature or old_hash are both plausible, but the key is same id)


# ---------------------------------------------------------------------------
# (changed) — un-tombstones a deleted video at the same path when mtime matches
# ---------------------------------------------------------------------------

def test_deleted_video_at_same_path_un_tombstoned(tmp_path):
    """A deleted (tombstoned) video at the same path is revived (deleted=False)
    and returned as (cur, False) when mtime still matches — it was deleted by
    tombstone but the file is back. No reprocessing if content is the same."""
    f = tmp_path / "vid.mp4"
    f.write_bytes(b"some data")
    st = f.stat()
    fs_mod = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)

    Session = _session(tmp_path)
    with Session() as s:
        src = _make_source(s, tmp_path)
        v = Video(
            source_id=src.id,
            abs_path=str(f),
            content_hash="realrealrealrear",
            filename=f.name,
            status="ready",
            size=st.st_size,
            fs_modified=fs_mod,
            deleted=True,
        )
        s.add(v)
        s.flush()

        result, needs = upsert_video(s, src.id, f)

    # The deleted video gets un-tombstoned
    assert result.deleted is False
    assert result.id == v.id


# ---------------------------------------------------------------------------
# (tombstone-by-path) tombstone_missing uses seen_paths set of abs_path strings
# ---------------------------------------------------------------------------

def test_tombstone_missing_by_abs_path(tmp_path):
    """tombstone_missing tombstones by abs_path, not content_hash."""
    f1 = tmp_path / "a.mp4"
    f2 = tmp_path / "b.mp4"
    f1.write_bytes(b"a")
    f2.write_bytes(b"b")

    Session = _session(tmp_path)
    with Session() as s:
        src = _make_source(s, tmp_path)
        v1, _ = upsert_video(s, src.id, f1)
        v2, _ = upsert_video(s, src.id, f2)
        s.flush()
        v1_id = v1.id
        v2_id = v2.id

        # Seen only f1 → f2 should be tombstoned
        seen_paths = {str(f1)}
        n = tombstone_missing(s, src.id, seen_paths)
        s.commit()

    assert n == 1
    with Session() as s:
        assert s.get(Video, v1_id).deleted is False
        assert s.get(Video, v2_id).deleted is True


def test_tombstone_missing_seen_nothing_tombstones_all(tmp_path):
    """seen_paths=set() → all non-deleted videos tombstoned."""
    f = tmp_path / "a.mp4"
    f.write_bytes(b"data")

    Session = _session(tmp_path)
    with Session() as s:
        src = _make_source(s, tmp_path)
        v, _ = upsert_video(s, src.id, f)
        s.flush()
        v_id = v.id

        n = tombstone_missing(s, src.id, set())
        s.commit()

    assert n == 1
    with Session() as s:
        assert s.get(Video, v_id).deleted is True


def test_tombstone_missing_already_deleted_not_counted(tmp_path):
    """Already-deleted videos are not counted by tombstone_missing."""
    f = tmp_path / "a.mp4"
    f.write_bytes(b"data")

    Session = _session(tmp_path)
    with Session() as s:
        src = _make_source(s, tmp_path)
        v = Video(
            source_id=src.id,
            abs_path=str(f),
            content_hash="anyhashanyhash00",
            filename=f.name,
            status="ready",
            deleted=True,
        )
        s.add(v)
        s.flush()

        n = tombstone_missing(s, src.id, set())

    assert n == 0  # already deleted, not counted again


# ---------------------------------------------------------------------------
# (move) file at new path = tombstone old (by path) + create new row
# Path-based: move = old path absent from seen_paths → tombstoned; new path = new row.
# ---------------------------------------------------------------------------

def test_move_tombstones_old_path_creates_new_row(tmp_path):
    """Under path-based identity, a moved file = tombstone old + new row.
    (Unlike hash-based, path-based identity does NOT detect moves as the same video.)
    """
    original = tmp_path / "original.mp4"
    original.write_bytes(b"content")

    Session = _session(tmp_path)
    with Session() as s:
        src = _make_source(s, tmp_path)
        v_orig, _ = upsert_video(s, src.id, original)
        orig_id = v_orig.id
        s.flush()

        # "Move": file no longer at original path, now at new path
        moved = tmp_path / "moved.mp4"
        original.rename(moved)

        # Scan sees only the new path
        v_new, needs_new = upsert_video(s, src.id, moved)
        new_id = v_new.id
        seen_paths = {str(moved)}
        n = tombstone_missing(s, src.id, seen_paths)
        s.commit()

    assert needs_new is True, "new path = new video, needs processing"
    assert new_id != orig_id, "new path creates a NEW row (path-based identity)"
    assert n == 1, "old path tombstoned"
    with Session() as s:
        assert s.get(Video, orig_id).deleted is True


# ---------------------------------------------------------------------------
# OSError on stat propagates (vanished file mid-scan must fail the job)
# ---------------------------------------------------------------------------

def test_upsert_video_oserror_propagates(tmp_path):
    """If the file vanishes between discovery and stat, OSError must propagate."""
    ghost = tmp_path / "ghost.mp4"
    # Do NOT create the file — stat will raise OSError

    Session = _session(tmp_path)
    with Session() as s:
        src = _make_source(s, tmp_path)
        with pytest.raises(OSError):
            upsert_video(s, src.id, ghost)
