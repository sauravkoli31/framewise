"""Media-pipeline job handlers: SCAN_SOURCE -> PROBE -> THUMBNAIL ->
SAMPLE_FRAMES -> ready. Registered on import (the worker entrypoint imports
this module). DB writes go through a Session bound to the handler's connection.

DATA_DIR is read from settings at import; tests monkeypatch it.
"""
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from framewise.config import get_settings
from framewise.contracts.enums import JobType, VideoStatus
from framewise.db.models import DetectionFrame, PreviewFrame, Source, Video
from framewise.jobs import queue as q
from framewise.media import frames as frames_mod
from framewise.media import probe as probe_mod
from framewise.media import thumbnail as thumb_mod
from framewise.jobs.logs import log_event
from framewise.sources.rescan import tombstone_missing, upsert_video
from framewise.sources.service import SOURCE_OP_LOCK_NS
from framewise.sources.walk import discover_videos
from framewise.worker.registry import register

DATA_DIR = get_settings().data_dir

# Frames sampled evenly across each video, reused to build the on-demand hover
# preview (the more frames, the smoother the loop). Tunable.
PREVIEW_FRAME_COUNT = 30


def _video(session: Session, video_id: int) -> Video:
    v = session.scalar(select(Video).where(Video.id == video_id))
    if v is None:
        raise RuntimeError(f"video {video_id} not found")
    return v


@contextmanager
def _video_txn(ctx, video_id: int):
    """Yield (session, video) on a Session bound to the worker connection;
    commit on success. On ANY exception, roll back, then mark the video FAILED
    (with the error message) in a fresh transaction and re-raise — so the
    video's status reflects the failure (the UI and Plan 2's status filtering
    rely on it) while the job itself still fails via run_once's q.fail."""
    s = Session(bind=ctx["conn"])
    try:
        v = _video(s, video_id)
        yield s, v
        s.commit()
    except Exception as exc:
        s.rollback()
        from framewise.faces.inference import RemoteUnavailable
        # A remote outage is the network's fault, not the video's — leave its
        # status untouched (resumable) instead of marking it FAILED.
        if not isinstance(exc, RemoteUnavailable):
            try:
                vf = _video(s, video_id)
                vf.status = VideoStatus.FAILED.value
                vf.error = str(exc)
                s.commit()
            except Exception:
                s.rollback()
        raise
    finally:
        s.close()


@register(JobType.SCAN_SOURCE)
def scan_source(payload, ctx):
    with Session(bind=ctx["conn"]) as s:
        # Peer of purge_source's lock (see SOURCE_OP_LOCK_NS): a delete/rebuild for
        # this source can't run while we upsert its videos, and once a delete has
        # committed this scan sees no source and exits cleanly below.
        if s.bind.dialect.name == "postgresql":
            s.execute(text("SELECT pg_advisory_xact_lock(:ns, :sid)"),
                      {"ns": SOURCE_OP_LOCK_NS, "sid": payload["source_id"]})
        src = s.scalar(select(Source).where(Source.id == payload["source_id"]))
        if src is None:
            raise RuntimeError("source not found")

        # Guard 1 — Availability: if the source root is not a readable directory,
        # the mount is offline or the path was never set up correctly.  Do NOT
        # run discovery or tombstone anything; just mark unavailable and bail out.
        root = Path(src.root_path)
        if not root.is_dir() or not os.access(root, os.R_OK):
            src.status = "unavailable"
            s.commit()
            log_event(ctx["conn"], "scan_source",
                      f"source path unavailable: {root}", job_id=ctx.get("job_id"))
            return

        # Guard 2 — Mass-tombstone: count existing non-deleted videos BEFORE the
        # walk so we can detect an offline/stale mount that yields 0 files while
        # the library is already populated.
        existing = s.scalar(select(func.count(Video.id)).where(
            Video.source_id == src.id, Video.deleted == False)) or 0  # noqa: E712

        seen: set[str] = set()  # abs_paths seen in this walk
        n = 0
        found_any = False
        last_beat = time.monotonic()
        for path in discover_videos(root):
            found_any = True
            v, needs = upsert_video(s, src.id, path)
            seen.add(v.abs_path)
            n += 1
            # Enqueue processing only for new/changed videos or ones still
            # pending. Unchanged existing videos (needs=False, status≠pending)
            # are left alone — their real content_hash is preserved and they
            # must NOT be re-hashed or re-probed.
            if needs or v.status == VideoStatus.PENDING.value:
                q.enqueue(s, JobType.PROBE, {"video_id": v.id}, priority=10)
                q.enqueue(s, JobType.HASH_VIDEO, {"video_id": v.id}, priority=200)
            if time.monotonic() - last_beat > 60:
                # Heartbeat the lease (on a separate connection) so a long scan
                # is not reclaimed mid-walk. We deliberately do NOT commit the
                # scan session here: the whole scan stays one transaction so the
                # PG advisory lock (scan<->purge/rebuild mutual exclusion) is
                # held for the entire walk — a mid-loop commit would release it.
                q.renew_lease(ctx["conn"], ctx.get("job_id"))
                last_beat = time.monotonic()

        if not found_any and existing:
            # Guard 2 — populated source yielded nothing → almost certainly an
            # offline/empty mount, not a real mass-deletion. Do NOT tombstone.
            src.status = "unavailable"
            s.commit()
            log_event(ctx["conn"], "scan_source",
                      "source yielded 0 files but has existing videos — skipping tombstone "
                      "(likely offline mount)", job_id=ctx.get("job_id"))
            return

        tombstone_missing(s, src.id, seen)
        src.status = "idle"
        src.last_scanned_at = datetime.now(timezone.utc)
        s.commit()
    log_event(ctx["conn"], "scan_source", f"discovered {n} video(s)", job_id=ctx.get("job_id"))


@register(JobType.PROBE)
def probe_video(payload, ctx):
    with _video_txn(ctx, payload["video_id"]) as (s, v):
        # (No durable PROBING write: the whole probe runs in one transaction, so
        # an intermediate status would never be observable. The next persisted
        # status is THUMBNAILING below.)
        st = Path(v.abs_path).stat()
        v.fs_modified = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
        birth = getattr(st, "st_birthtime", None)
        if birth:
            v.fs_created = datetime.fromtimestamp(birth, tz=timezone.utc)
        meta = probe_mod.probe(Path(v.abs_path))
        v.container, v.video_codec, v.audio_codec = meta.container, meta.video_codec, meta.audio_codec
        v.duration, v.width, v.height, v.fps = meta.duration, meta.width, meta.height, meta.fps
        v.size, v.playable = meta.size, meta.playable
        v.status = VideoStatus.THUMBNAILING.value
        q.enqueue(s, JobType.THUMBNAIL, {"video_id": v.id}, priority=20)


@register(JobType.THUMBNAIL)
def thumbnail_video(payload, ctx):
    with _video_txn(ctx, payload["video_id"]) as (s, v):
        ts = (v.duration or 2.0) / 2.0
        v.thumbnail_sha = thumb_mod.make_thumbnail(Path(v.abs_path), ts, DATA_DIR)
        v.status = VideoStatus.SAMPLING.value
        q.enqueue(s, JobType.SAMPLE_FRAMES, {"video_id": v.id}, priority=30)


@register(JobType.SAMPLE_FRAMES)
def sample_frames_video(payload, ctx):
    with _video_txn(ctx, payload["video_id"]) as (s, v):
        dur = v.duration or 2.0
        for ts, sha in frames_mod.sample_preview_frames(Path(v.abs_path), dur, PREVIEW_FRAME_COUNT, DATA_DIR):
            s.add(PreviewFrame(video_id=v.id, ts_seconds=ts, image_sha=sha))
        for ts, sha in frames_mod.sample_detection_frames(Path(v.abs_path), dur, DATA_DIR):
            s.add(DetectionFrame(video_id=v.id, ts_seconds=ts, image_sha=sha))
        # Frames sampled; hand off to face detection (Plan 2a).
        v.status = VideoStatus.DETECTING.value
        q.enqueue(s, JobType.DETECT_FACES, {"video_id": v.id}, priority=40)


@register(JobType.HASH_VIDEO)
def hash_video(payload: dict, ctx: dict) -> None:
    """Compute and store the real content hash (xxh64) for a single video.

    This is a low-priority background job enqueued after path-based scan. It
    replaces any cheap placeholder hash that was written at scan time with the
    true file-content hash. On an unreadable file (offline mount, etc.) it logs
    and returns without raising — the job can be retried or superseded by the
    next scan.
    """
    from framewise.contracts.identity import content_hash as _content_hash

    with Session(bind=ctx["conn"]) as s:
        v = s.scalar(select(Video).where(Video.id == payload["video_id"]))
        if v is None or v.deleted:
            return
        try:
            real = _content_hash(Path(v.abs_path))
        except OSError:
            log_event(ctx["conn"], "hash_video",
                      f"unreadable: {v.abs_path}", job_id=ctx.get("job_id"))
            return
        v.content_hash = real
        s.commit()
