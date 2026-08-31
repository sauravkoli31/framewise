import os
"""A rescan racing an undrained first scan must not double-enqueue the pipeline.

The scan enqueues PROBE/HASH_VIDEO for new/changed/pending videos; a second
SCAN_SOURCE that runs before the first scan's PROBE drains (scan priority beats
PROBE priority) sees the video still PENDING and would enqueue a second
PROBE+HASH — doubling every downstream job. enqueue_unless_pending suppresses
the duplicate while a queued-or-running job of the same type exists for the
same video.
"""
from sqlalchemy import func, select

from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Job, Source
from framewise.contracts.enums import JobType
from framewise.jobs import queue as q
from framewise.worker.loop import run_once

import framewise.media.handlers as H  # noqa: F401  (registers SCAN_SOURCE etc.)


def _setup(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def _job_count(s, job_type: JobType) -> int:
    return s.scalar(select(func.count(Job.id)).where(Job.type == job_type.value))


# ── unit: enqueue_unless_pending ─────────────────────────────────────────────

def test_enqueue_unless_pending_blocks_queued_and_running(tmp_path):
    eng, Session = _setup(tmp_path)
    with Session() as s:
        assert q.enqueue_unless_pending(s, JobType.PROBE, {"video_id": 7}) is not None
        # queued duplicate suppressed
        assert q.enqueue_unless_pending(s, JobType.PROBE, {"video_id": 7}) is None
        # a different video is NOT suppressed
        assert q.enqueue_unless_pending(s, JobType.PROBE, {"video_id": 8}) is not None
        # a different type for the same video is NOT suppressed
        assert q.enqueue_unless_pending(s, JobType.HASH_VIDEO, {"video_id": 7}) is not None
        s.commit()

    with eng.connect() as conn:
        job = q.claim_next(conn, "w1", 60)  # PROBE video 7 -> running
        assert job is not None and job["payload"] == {"video_id": 7}

    with Session() as s:
        # RUNNING also blocks (unlike enqueue_coalesced) — the running job is
        # already doing this video's work.
        assert q.enqueue_unless_pending(s, JobType.PROBE, {"video_id": 7}) is None
        s.commit()

    with eng.connect() as conn:
        q.complete(conn, job["id"])

    with Session() as s:
        # done no longer blocks: a genuine later re-run may enqueue again
        assert q.enqueue_unless_pending(s, JobType.PROBE, {"video_id": 7}) is not None


# ── integration: back-to-back scans enqueue the pipeline exactly once ────────

def test_second_scan_before_probe_drains_does_not_double_enqueue(tmp_path):
    eng, Session = _setup(tmp_path)
    srcdir = tmp_path / "media"
    srcdir.mkdir()
    (srcdir / "new.mp4").write_bytes(b"\x00" * 64)

    with Session() as s:
        src = Source(label="race", root_path=str(srcdir))
        s.add(src); s.flush()
        src_id = src.id
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src_id}, priority=5)
        s.commit()

    # First scan: upserts the video (PENDING) and enqueues PROBE + HASH_VIDEO.
    with eng.connect() as conn:
        run_once(conn, "w-test")

    # Second scan enqueued at scan priority (5) — claimed BEFORE the queued
    # PROBE (40), exactly the race from the bug. The video is still PENDING.
    with Session() as s:
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src_id}, priority=5)
        s.commit()
    with eng.connect() as conn:
        run_once(conn, "w-test")

    with Session() as s:
        assert _job_count(s, JobType.PROBE) == 1, "second scan must not enqueue a 2nd PROBE"
        assert _job_count(s, JobType.HASH_VIDEO) == 1, "second scan must not enqueue a 2nd HASH_VIDEO"
        probe = s.scalar(select(Job).where(Job.type == JobType.PROBE.value))
        assert probe.priority == 40, (
            "probe backlog must yield to the first video's downstream stages")
