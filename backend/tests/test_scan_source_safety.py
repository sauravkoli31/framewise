import os
"""Tests for the data-loss safety guards in the scan_source handler.

An offline/empty/unreadable source mount must NEVER tombstone the library —
this is the guard against the real past incident where a bad purge wiped
all videos from a live library.

Guard 1 — Availability: if root_path is not a readable directory, set
           Source.status="unavailable" and return without touching videos.
Guard 2 — Mass-tombstone: if discover_videos yields 0 files while the source
           has ≥1 non-deleted video, treat as offline mount; same bailout.
"""
import pytest
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, Job
from framewise.contracts.enums import JobType
from framewise.jobs import queue as q
from framewise.worker.loop import run_once

# Importing the handlers registers them with the worker registry.
import framewise.media.handlers as H  # noqa: F401


def _setup(tmp_path):
    """Return (eng, Session) with a fresh in-memory legacy database DB."""
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def _drain(eng, limit=50):
    """Drain the job queue via run_once until idle or limit reached."""
    with eng.connect() as conn:
        for _ in range(limit):
            if not run_once(conn, "w-test"):
                break


# ── (a) root_path does not exist ─────────────────────────────────────────────

def test_unavailable_when_path_missing(tmp_path):
    """If Source.root_path does not exist, scan_source must set
    status='unavailable' and must NOT tombstone existing videos."""
    eng, Session = _setup(tmp_path)
    ghost_dir = tmp_path / "does_not_exist"
    # ghost_dir is intentionally NOT created

    with Session() as s:
        src = Source(label="offline", root_path=str(ghost_dir))
        s.add(src); s.flush()
        src_id = src.id
        # Pre-existing video: simulate a library that was populated before the
        # mount went offline.
        v = Video(
            source_id=src_id,
            abs_path=str(ghost_dir / "movie.mp4"),
            content_hash="aabbcc",
            filename="movie.mp4",
            status="ready",
        )
        s.add(v); s.flush()
        vid_id = v.id
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src_id})
        s.commit()

    _drain(eng)

    with Session() as s:
        src = s.get(Source, src_id)
        assert src.status == "unavailable", (
            f"expected status='unavailable', got '{src.status}'"
        )
        vid = s.get(Video, vid_id)
        assert vid.deleted is False, (
            "existing video must NOT be tombstoned when source path is missing"
        )


# ── (b) root_path exists but is empty while source has non-deleted videos ────

def test_unavailable_when_dir_empty_but_has_videos(tmp_path):
    """If the source dir exists and is readable but yields 0 files while the
    source still has ≥1 non-deleted video, treat as offline/stale mount:
    set status='unavailable' and do NOT tombstone."""
    eng, Session = _setup(tmp_path)
    srcdir = tmp_path / "mount"
    srcdir.mkdir()  # exists + readable, but empty (no video files)

    with Session() as s:
        src = Source(label="empty_mount", root_path=str(srcdir))
        s.add(src); s.flush()
        src_id = src.id
        v = Video(
            source_id=src_id,
            abs_path=str(srcdir / "film.mp4"),
            content_hash="112233",
            filename="film.mp4",
            status="ready",
        )
        s.add(v); s.flush()
        vid_id = v.id
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src_id})
        s.commit()

    _drain(eng)

    with Session() as s:
        src = s.get(Source, src_id)
        assert src.status == "unavailable", (
            f"expected status='unavailable', got '{src.status}'"
        )
        vid = s.get(Video, vid_id)
        assert vid.deleted is False, (
            "existing video must NOT be tombstoned when mount appears empty"
        )


# ── (c) healthy scan: discovers files, tombstones genuinely missing ones ─────

def test_healthy_scan_tombstones_only_missing(tmp_path):
    """On a healthy scan:
    - A video file that exists on disk is upserted (not tombstoned).
    - A stale DB video whose file has been deleted IS tombstoned.
    - src.status is set to 'idle'.
    """
    eng, Session = _setup(tmp_path)
    srcdir = tmp_path / "media"
    srcdir.mkdir()

    # A real (touched) .mp4 file that the scanner will find.
    live_file = srcdir / "live.mp4"
    live_file.write_bytes(b"\x00" * 64)  # minimal non-empty file

    with Session() as s:
        src = Source(label="healthy", root_path=str(srcdir))
        s.add(src); s.flush()
        src_id = src.id

        # Stale DB entry whose file no longer exists on disk.
        stale = Video(
            source_id=src_id,
            abs_path=str(srcdir / "stale.mp4"),
            content_hash="deadbeef",
            filename="stale.mp4",
            status="ready",
        )
        s.add(stale); s.flush()
        stale_id = stale.id

        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src_id})
        s.commit()

    _drain(eng)

    with Session() as s:
        src = s.get(Source, src_id)
        assert src.status == "idle", (
            f"expected status='idle' on healthy scan, got '{src.status}'"
        )
        # The live file must have been upserted (a Video row for it).
        live_count = s.scalar(
            select(func.count(Video.id)).where(
                Video.source_id == src_id,
                Video.abs_path == str(live_file),
                Video.deleted == False,  # noqa: E712
            )
        )
        assert live_count == 1, "live file must be upserted as a non-deleted Video"

        # The stale video must be tombstoned.
        stale_vid = s.get(Video, stale_id)
        assert stale_vid.deleted is True, (
            "stale DB video whose file is gone must be tombstoned on a healthy scan"
        )


# ── (d) path-based: new file gets PROBE + HASH_VIDEO enqueued ────────────────

def test_new_file_enqueues_probe_and_hash(tmp_path):
    """A brand-new video file in a healthy scan must enqueue both a PROBE job
    and a HASH_VIDEO job (deferred real hash computation)."""
    eng, Session = _setup(tmp_path)
    srcdir = tmp_path / "media"
    srcdir.mkdir()

    new_file = srcdir / "new.mp4"
    new_file.write_bytes(b"\x00" * 64)

    with Session() as s:
        src = Source(label="probe_hash", root_path=str(srcdir))
        s.add(src); s.flush()
        src_id = src.id
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src_id})
        s.commit()

    # Only drain the SCAN_SOURCE job — not the downstream jobs, so we can
    # inspect exactly what it enqueued without further side-effects.
    with eng.connect() as conn:
        run_once(conn, "w-test")  # one SCAN_SOURCE job

    with Session() as s:
        probe_count = s.scalar(
            select(func.count(Job.id)).where(Job.type == JobType.PROBE.value)
        )
        hash_count = s.scalar(
            select(func.count(Job.id)).where(Job.type == JobType.HASH_VIDEO.value)
        )
        assert probe_count == 1, "scan must enqueue PROBE for new file"
        assert hash_count == 1, "scan must enqueue HASH_VIDEO for new file"


# ── (e) path-based: unchanged existing video enqueues NEITHER ────────────────

def test_unchanged_existing_video_no_probe_no_hash(tmp_path):
    """An existing video whose file has not changed (mtime matches) must NOT
    cause PROBE or HASH_VIDEO to be re-enqueued. This is the safety invariant
    that prevents the whole library from being re-hashed on every scan."""
    eng, Session = _setup(tmp_path)
    srcdir = tmp_path / "media"
    srcdir.mkdir()

    existing_file = srcdir / "existing.mp4"
    existing_file.write_bytes(b"\x00" * 128)
    st = existing_file.stat()
    fs_mod = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)

    with Session() as s:
        src = Source(label="no_reprocess", root_path=str(srcdir))
        s.add(src); s.flush()
        src_id = src.id
        # Pre-existing video with matching size and mtime, real hash, status=ready.
        v = Video(
            source_id=src_id,
            abs_path=str(existing_file),
            content_hash="realhashrealhash",
            filename=existing_file.name,
            status="ready",
            size=st.st_size,
            fs_modified=fs_mod,
        )
        s.add(v); s.flush()
        vid_id = v.id
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src_id})
        s.commit()

    # Run only the SCAN_SOURCE job.
    with eng.connect() as conn:
        run_once(conn, "w-test")

    with Session() as s:
        probe_count = s.scalar(
            select(func.count(Job.id)).where(Job.type == JobType.PROBE.value)
        )
        hash_count = s.scalar(
            select(func.count(Job.id)).where(Job.type == JobType.HASH_VIDEO.value)
        )
        assert probe_count == 0, "unchanged video must NOT get a PROBE job"
        assert hash_count == 0, "unchanged video must NOT get a HASH_VIDEO job"

        # Video row untouched
        vid = s.get(Video, vid_id)
        assert vid.status == "ready"
        assert vid.content_hash == "realhashrealhash"
        assert vid.deleted is False


# ── (f) C3: rescanning an UNAVAILABLE source whose mount returned recovers it ─

def test_rescan_recovers_unavailable_source(tmp_path):
    """A source parked at status='unavailable' (offline mount) whose root is now a
    readable directory with files must RE-CLAIM and recover on rescan: discovery
    re-runs and the source releases back to 'idle' (C3 — master recovered it; the
    port wedged it because 'unavailable' wasn't a claimable state)."""
    eng, Session = _setup(tmp_path)
    srcdir = tmp_path / "media"
    srcdir.mkdir()
    live_file = srcdir / "live.mp4"
    live_file.write_bytes(b"\x00" * 64)

    with Session() as s:
        # Seed the source ALREADY parked at 'unavailable' (a prior offline scan).
        src = Source(label="recovered", root_path=str(srcdir), status="unavailable")
        s.add(src); s.flush()
        src_id = src.id
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src_id})
        s.commit()

    # Run only the SCAN_SOURCE job (downstream PROBE etc. are irrelevant here).
    with eng.connect() as conn:
        run_once(conn, "w-test")

    with Session() as s:
        src = s.get(Source, src_id)
        assert src.status == "idle", (
            f"unavailable source must recover to 'idle' on a healthy rescan, "
            f"got '{src.status}'"
        )
        # Discovery actually re-ran: the live file is now a non-deleted Video.
        live_count = s.scalar(
            select(func.count(Video.id)).where(
                Video.source_id == src_id,
                Video.abs_path == str(live_file),
                Video.deleted == False,  # noqa: E712
            )
        )
        assert live_count == 1, "rescan of recovered mount must upsert discovered files"
