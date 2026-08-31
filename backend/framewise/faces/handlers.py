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
import time
from pathlib import Path

import cv2

from framewise.config import get_settings
from framewise.contracts.embeddings import embedding_vector
from framewise.contracts.enums import JobType, VideoStatus
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import DetectionFrame, Face
from framewise.faces.backends import resolve_ml_config, backend_for
from framewise.jobs.logs import log_event
from framewise.media.artifacts import save_image_bytes
from framewise.media.handlers import _video_txn
from framewise.jobs.registry import register
from sqlalchemy import delete, select

# Stable key for the Postgres advisory lock that serializes recluster_job across
# concurrent workers (recluster + auto_merge + hero + READY-flip all assume one
# writer). Arbitrary constant; only needs to be unique among our advisory locks.
RECLUSTER_LOCK_KEY = 815432

# Heartbeat cadence (seconds of monotonic time) for renewing a long recluster's
# job lease so ``reclaim_orphans`` doesn't requeue it mid-run. Mirrors _scan_body's
# ~60s beat; a module constant so tests can force the cadence.
_LEASE_HEARTBEAT_SECS = 60

# Commit cadence (clusters) for the hero I/O phase so it doesn't hold the backend
# write lock for its whole duration (issue #7). Module constant so tests can force it.
_HERO_COMMIT_EVERY = 50

DATA_DIR: Path = get_settings().data_dir


@register(JobType.DETECT_FACES)
def detect_faces(payload: dict, ctx: dict) -> None:
    with _video_txn(ctx, payload["video_id"]) as (s, v):
        # A crash after this handler commits but before q.complete can replay the
        # same job. READY proves the committed detection already succeeded; keep
        # its face/cluster ids stable (and preserve any review performed since).
        if v.status == VideoStatus.READY.value:
            return
        # Idempotent under retry: clear any partial faces first.
        s.execute(delete(Face).where(Face.video_id == v.id))
        frames = list(s.scalars(
            select(DetectionFrame).where(DetectionFrame.video_id == v.id)))
        cfg_ml = resolve_ml_config(s)
        backend = backend_for(cfg_ml)
        # backend_for builds a fresh backend per job; if it holds a connection
        # (RemoteBackend's lazily-created httpx.Client), we're the owner and
        # must close it here. LocalBackend has no close(); getattr no-ops.
        close_backend = getattr(backend, "close", None)

        # 1. Detect + embed every frame; COLLECT detections (do not crop/store yet).
        dets: list[dict] = []
        try:
            for start in range(0, len(frames), cfg_ml.batch_size):
                chunk = frames[start:start + cfg_ml.batch_size]
                images, used = [], []
                for fr in chunk:
                    img = cv2.imread(str(artifact_path(DATA_DIR, ArtifactKind.DETECTION, fr.image_sha)))
                    if img is None:
                        continue
                    images.append(img); used.append(fr)
                for fr, faces in zip(used, backend.process_frames(images)):
                    for idx, r in enumerate(faces):
                        dets.append({"frame_id": fr.id, "det_index": idx, "bbox": r.bbox,
                                     "det_score": float(r.det_score), "flags": int(r.flags),
                                     "embedding": r.embedding, "aligned": r.aligned})
        finally:
            if close_backend is not None:
                close_backend()

        # 2. Group within-video into distinct faces; pick one rep per group.
        from framewise.faces.cluster import (
            assign_online,
            cluster_video_unassigned,
            select_video_face_reps,
        )
        face_count = 0
        inserted_faces: list[tuple[Face, int]] = []
        if dets:
            labels, reps = select_video_face_reps(
                [d["embedding"] for d in dets],
                [d["det_score"] for d in dets],
                [d["flags"] for d in dets])
            # 3. Save ONE crop per group (the representative's aligned face).
            rep_sha: dict[int, str] = {}
            for g, ri in reps.items():
                ok, buf = cv2.imencode(".jpg", dets[ri]["aligned"])
                if ok:
                    rep_sha[g] = save_image_bytes(DATA_DIR, ArtifactKind.CROP, buf.tobytes())
                else:
                    # Rare: a representative crop failed to JPEG-encode; that whole
                    # within-video group is then skipped below. Surface it.
                    log_event(ctx["conn"], "detect_faces",
                              "crop imencode failed for a face group; group skipped",
                              level="warning", job_id=ctx.get("job_id"),
                              video_id=payload.get("video_id"))
            # 4. Insert all Face rows (all embeddings) sharing their group's crop.
            for i, d in enumerate(dets):
                sha = rep_sha.get(labels[i])
                if sha is None:        # rep crop failed to encode (rare) — skip the group
                    continue
                face = Face(
                    video_id=v.id, frame_id=d["frame_id"], det_index=d["det_index"],
                    bbox=[float(x) for x in d["bbox"]],
                    det_score=d["det_score"], crop_sha=sha,
                    embedding=embedding_vector(d["embedding"]),
                    quality_flags=d["flags"], aligned=True)
                s.add(face)
                inserted_faces.append((face, int(labels[i])))
                face_count += 1

        # Per-video readiness (F17): assign_online attaches this video's faces
        # to existing clusters where similar, then the video flips READY in this
        # same transaction — it never waits on the global recluster. The
        # coalesced RECLUSTER below is a consolidation/maintenance pass (groups
        # brand-new identities, auto-merges, recomputes heroes), not a readiness
        # gate.
        s.flush()
        assign_online(s, v.id)
        cluster_video_unassigned(
            s,
            v.id,
            {face.id: label for face, label in inserted_faces},
        )
        v.status = VideoStatus.READY.value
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
    from framewise.jobs import queue as q

    # Lease heartbeat (issue #17): full-library recluster + auto_merge + hero I/O
    # can outlast FRAMEWISE_JOB_LEASE_SECONDS; without renewal the periodic
    # reclaim_orphans requeues this job while it's still running and a second
    # worker re-runs it concurrently. renew_lease self-commits on a FRESH
    # connection (opened from conn.engine), so it never commits or disturbs this
    # handler's open transaction. No-op guard mirrors _scan_body: some call sites
    # (and tests) invoke the handler with a minimal ctx (no job_id/conn).
    conn = ctx.get("conn")
    job_id = ctx.get("job_id")
    last_beat = time.monotonic()

    def _beat() -> None:
        nonlocal last_beat
        if conn is not None and time.monotonic() - last_beat > _LEASE_HEARTBEAT_SECS:
            q.renew_lease(conn, job_id)
            last_beat = time.monotonic()

    with Session(bind=ctx["conn"]) as s:
        # Serialize across concurrent workers. We commit between the heavy phases,
        # so a transaction-scoped advisory lock
        # would release on the first commit and break serialization. Use a
        # SESSION-scoped advisory lock instead: it is held by the CONNECTION until
        # explicitly unlocked (or the connection closes) and therefore survives the
        # intermediate commits. The Session stays bound to ctx["conn"] and commit
        # never closes that connection, so lock+unlock run on the same connection.
        s.execute(text("SELECT pg_advisory_lock(:k)"), {"k": RECLUSTER_LOCK_KEY})
        try:
            recluster(s)
            s.commit()              # release the write lock before the next phase
            _beat()                 # clustering can be long on a big library
            from framewise.faces.merge import auto_merge_persons
            auto_merge_persons(s)
            s.commit()              # release the write lock before the next phase
            _beat()                 # auto-merge scans every person pair
            # Hero selection is the longest phase (reads + crops a detection frame
            # per cluster); pass _beat so it heartbeats between clusters and never
            # gets reclaimed mid-pass, and commit_every so it releases the write
            # lock periodically instead of holding it for the whole I/O pass.
            compute_cluster_heroes(s, heartbeat=_beat, commit_every=_HERO_COMMIT_EVERY)
            # Safety-net sweep: detect_faces flips its video READY per-video
            # (F17), so nothing normally sits in CLUSTERING anymore. This
            # catches legacy rows from before that change and any video left
            # mid-CLUSTERING by an interrupted deploy.
            s.execute(update(Video).where(Video.status == VS.CLUSTERING.value)
                      .values(status=VS.READY.value))
            s.commit()              # commits the READY flip + any tail heroes
        finally:
            # Always release the session-scoped lock on this same connection.
            s.rollback()
            s.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": RECLUSTER_LOCK_KEY})
            s.commit()
