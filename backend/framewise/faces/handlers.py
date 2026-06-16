"""DETECT_FACES job handler.

For each ``detection_frames`` row belonging to the video, reads the
content-addressed JPEG, runs the per-frame face pipeline (detect → align →
quality-gate → embed), and stores a ``Face`` row per detected face with:
- packed float32[512] ArcFace embedding
- content-addressed 112×112 aligned crop (JPEG, ArtifactKind.CROP)
- cluster_id / person_id NULL (clustering is Plan 2b)

Registered on import; the worker entrypoint imports this module.
DATA_DIR is read from settings at import time; tests monkeypatch it.
"""
import json
from pathlib import Path

import cv2

from framewise.config import get_settings
from framewise.contracts.embeddings import pack_embedding
from framewise.contracts.enums import JobType, VideoStatus
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import DetectionFrame, Face
from framewise.faces.backends import resolve_ml_config, backend_for
from framewise.jobs.logs import log_event
from framewise.media.artifacts import save_image_bytes
from framewise.media.handlers import _video_txn
from framewise.worker.registry import register
from sqlalchemy import delete, select

# Stable key for the Postgres advisory lock that serializes recluster_job across
# concurrent workers (recluster + auto_merge + hero + READY-flip all assume one
# writer). Arbitrary constant; only needs to be unique among our advisory locks.
RECLUSTER_LOCK_KEY = 815432

DATA_DIR: Path = get_settings().data_dir


@register(JobType.DETECT_FACES)
def detect_faces(payload: dict, ctx: dict) -> None:
    face_count = 0
    with _video_txn(ctx, payload["video_id"]) as (s, v):
        # Idempotent under retry: a prior partial run (crash mid-frame) may have
        # inserted some faces; clear them first so re-detection starts clean and
        # doesn't trip the uq_faces_natural(video_id,frame_id,det_index) unique
        # constraint. Crops are content-addressed (dedup), so re-creating them is
        # a no-op. (Plan 2b: don't clear faces a user has already named/locked.)
        s.execute(delete(Face).where(Face.video_id == v.id))
        frames = list(
            s.scalars(
                select(DetectionFrame).where(DetectionFrame.video_id == v.id)
            )
        )
        cfg = resolve_ml_config(s)
        backend = backend_for(cfg)
        for start in range(0, len(frames), cfg.batch_size):
            chunk = frames[start:start + cfg.batch_size]
            images, used = [], []
            for fr in chunk:
                img_path = artifact_path(DATA_DIR, ArtifactKind.DETECTION, fr.image_sha)
                img = cv2.imread(str(img_path))
                if img is None:
                    continue
                images.append(img)
                used.append(fr)
            for fr, faces in zip(used, backend.process_frames(images)):
                for idx, r in enumerate(faces):
                    ok, buf = cv2.imencode(".jpg", r.aligned)
                    if not ok:
                        continue
                    crop_sha = save_image_bytes(DATA_DIR, ArtifactKind.CROP, buf.tobytes())
                    s.add(Face(
                        video_id=v.id,
                        frame_id=fr.id,
                        det_index=idx,
                        bbox=json.dumps([float(x) for x in r.bbox]),
                        det_score=float(r.det_score),
                        crop_sha=crop_sha,
                        embedding=pack_embedding(r.embedding),
                        quality_flags=int(r.flags),
                        aligned=True,
                    ))
                    face_count += 1
        # Faces stored. Try a quick online assignment to known people, then hand
        # off to a batch recluster; the video is READY only after clustering.
        from framewise.faces.cluster import assign_online
        assign_online(s, v.id)
        v.status = VideoStatus.CLUSTERING.value
        from framewise.jobs import queue as q
        q.enqueue_coalesced(s, JobType.RECLUSTER, {"reason": f"video:{v.id}"}, priority=50)
    log_event(ctx["conn"], "detect_faces", f"detected {face_count} face(s)",
              job_id=ctx.get("job_id"), video_id=payload.get("video_id"))


@register(JobType.RECLUSTER)
def recluster_job(payload: dict, ctx: dict) -> None:
    from sqlalchemy.orm import Session
    from sqlalchemy import text, update
    from framewise.contracts.enums import VideoStatus as VS
    from framewise.db.models import Video
    from framewise.faces.cluster import recluster
    from framewise.faces.hero import compute_cluster_heroes
    with Session(bind=ctx["conn"]) as s:
        # Serialize across concurrent workers on Postgres: hold a txn-scoped
        # advisory lock for the whole recluster body (released on commit). The
        # body rebuilds global clusters and flips CLUSTERING->READY, which assume
        # a single writer. SQLite needs nothing (single writer already serializes).
        if s.bind.dialect.name == "postgresql":
            s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": RECLUSTER_LOCK_KEY})
        recluster(s)
        from framewise.faces.merge import auto_merge_persons
        auto_merge_persons(s)
        compute_cluster_heroes(s)
        # Flip any video still in CLUSTERING to READY. Plan-2b simplification:
        # single serialized worker makes this safe. Plan 2c makes it per-video-precise.
        s.execute(update(Video).where(Video.status == VS.CLUSTERING.value)
                  .values(status=VS.READY.value))
        s.commit()
