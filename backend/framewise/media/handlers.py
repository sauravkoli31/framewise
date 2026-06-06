"""Media-pipeline job handlers: SCAN_SOURCE -> PROBE -> THUMBNAIL ->
SAMPLE_FRAMES -> ready. Registered on import (the worker entrypoint imports
this module). DB writes go through a Session bound to the handler's connection.

DATA_DIR is read from settings at import; tests monkeypatch it.
"""
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.config import get_settings
from framewise.contracts.enums import JobType, VideoStatus
from framewise.db.models import DetectionFrame, PreviewFrame, Source, Video
from framewise.jobs import queue as q
from framewise.media import frames as frames_mod
from framewise.media import probe as probe_mod
from framewise.media import thumbnail as thumb_mod
from framewise.sources.rescan import tombstone_missing, upsert_video
from framewise.sources.walk import discover_videos
from framewise.worker.registry import register

DATA_DIR = get_settings().data_dir


def _video(session: Session, video_id: int) -> Video:
    v = session.scalar(select(Video).where(Video.id == video_id))
    if v is None:
        raise RuntimeError(f"video {video_id} not found")
    return v


@register(JobType.SCAN_SOURCE)
def scan_source(payload, ctx):
    with Session(bind=ctx["conn"]) as s:
        src = s.scalar(select(Source).where(Source.id == payload["source_id"]))
        if src is None:
            raise RuntimeError("source not found")
        seen: set[str] = set()
        for path in discover_videos(Path(src.root_path)):
            v, created = upsert_video(s, src.id, path)
            seen.add(v.content_hash)
            # Only (re)process new videos or ones that never finished. A moved
            # video (created=False) keeps its valid metadata/thumbnail/frames —
            # only its path was updated — so it must NOT be reprocessed, and an
            # already-ready video must not regress through the pipeline.
            if created or v.status == VideoStatus.PENDING.value:
                q.enqueue(s, JobType.PROBE, {"video_id": v.id}, priority=10)
        tombstone_missing(s, src.id, seen)
        src.last_scanned_at = datetime.now(timezone.utc)
        s.commit()


@register(JobType.PROBE)
def probe_video(payload, ctx):
    with Session(bind=ctx["conn"]) as s:
        v = _video(s, payload["video_id"])
        # (No durable PROBING write: the whole probe runs in one transaction, so
        # an intermediate status would never be observable. The next persisted
        # status is THUMBNAILING below.)
        meta = probe_mod.probe(Path(v.abs_path))
        v.container, v.video_codec, v.audio_codec = meta.container, meta.video_codec, meta.audio_codec
        v.duration, v.width, v.height, v.fps = meta.duration, meta.width, meta.height, meta.fps
        v.size, v.playable = meta.size, meta.playable
        v.status = VideoStatus.THUMBNAILING.value
        q.enqueue(s, JobType.THUMBNAIL, {"video_id": v.id}, priority=20)
        s.commit()


@register(JobType.THUMBNAIL)
def thumbnail_video(payload, ctx):
    with Session(bind=ctx["conn"]) as s:
        v = _video(s, payload["video_id"])
        ts = (v.duration or 2.0) / 2.0
        v.thumbnail_sha = thumb_mod.make_thumbnail(Path(v.abs_path), ts, DATA_DIR)
        v.status = VideoStatus.SAMPLING.value
        q.enqueue(s, JobType.SAMPLE_FRAMES, {"video_id": v.id}, priority=30)
        s.commit()


@register(JobType.SAMPLE_FRAMES)
def sample_frames_video(payload, ctx):
    with Session(bind=ctx["conn"]) as s:
        v = _video(s, payload["video_id"])
        dur = v.duration or 2.0
        for ts, sha in frames_mod.sample_preview_frames(Path(v.abs_path), dur, 15, DATA_DIR):
            s.add(PreviewFrame(video_id=v.id, ts_seconds=ts, image_sha=sha))
        for ts, sha in frames_mod.sample_detection_frames(Path(v.abs_path), dur, DATA_DIR):
            s.add(DetectionFrame(video_id=v.id, ts_seconds=ts, image_sha=sha))
        # Plan 1 terminal stage. Plan 2 changes this to enqueue DETECT_FACES.
        v.status = VideoStatus.READY.value
        s.commit()
