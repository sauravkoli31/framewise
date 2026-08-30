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

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from framewise.config import get_settings
from framewise.contracts.enums import JobType, VideoStatus
from framewise.db.models import (
    DetectionFrame, Face, FaceConstraint, PreviewFrame, Source, Video,
)
from framewise.jobs import queue as q
from framewise.media import frames as frames_mod
from framewise.media import probe as probe_mod
from framewise.media import thumbnail as thumb_mod
from framewise.jobs.logs import log_event
from framewise.sources import source_ops
from framewise.sources.rescan import tombstone_missing, upsert_video
from framewise.sources.walk import WalkErrors, discover_video_entries
from framewise.jobs.registry import register

DATA_DIR = get_settings().data_dir
SCAN_WORKERS = get_settings().scan_workers

# How long a SCANNING claim is leased through the source_ops engine. Scanning is
# bounded (a directory walk + per-file upsert) but a slow NAS walk can take a while,
# so lease generously; the orchestrator's reclaim sweep frees it if the worker dies.
SCAN_LEASE_SECONDS = 600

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


class _SourceUnavailable(Exception):
    """Raised by ``_scan_body`` when the source root is offline/unreadable or a
    populated source suddenly yields 0 files (Guard 1 / Guard 2). The scan wrapper
    catches it and parks the source in the terminal ``"unavailable"`` status WITHOUT
    tombstoning — distinct from a real scan failure (which still releases to idle).
    Carries the human-readable reason for the activity log."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _scan_body(s: Session, source_id: int) -> int:
    """Master's scan WORK, factored out so the source_ops wrapper can run it in
    three modes (claimed SCANNING / rebuild rescan / nothing). Runs INSIDE the
    caller's transaction (the caller commits/rolls back + handles the status).

    Preserves all of master's current scan logic:
      * availability guard (offline/unreadable root) -> ``_SourceUnavailable``
      * mass-tombstone guard (populated source yielding 0 files) -> ``_SourceUnavailable``
      * path-based ``upsert_video`` returning ``(v, needs)``
      * enqueue ``PROBE`` + ``HASH_VIDEO`` only for new/changed/pending videos
      * lease heartbeat every ~60 s (now a fresh-connection renew is safe because the
        state engine — not a txn-scoped advisory lock — provides serialization)
      * ``tombstone_missing`` keyed on **abs_path**
      * stamp ``last_scanned_at``

    Returns the count of files walked. Does NOT write ``src.status`` — the lifecycle
    status (idle/scanning) is owned by the source_ops engine via the wrapper's
    claim/release. The only status this body asserts is the TERMINAL ``"unavailable"``
    signal, surfaced as ``_SourceUnavailable`` for the wrapper to apply.
    """
    src = s.scalar(select(Source).where(Source.id == source_id))
    if src is None:
        raise RuntimeError("source not found")

    # Guard 1 — Availability: if the source root is not a readable directory,
    # the mount is offline or the path was never set up correctly. Do NOT run
    # discovery or tombstone anything; signal unavailable and bail out.
    root = Path(src.root_path)
    if not root.is_dir() or not os.access(root, os.R_OK):
        raise _SourceUnavailable(f"source path unavailable: {root}")

    # Fetch the source's videos once. This replaces one SELECT per discovered
    # file on rescans; ordering preserves the legacy lowest-id-wins behavior for
    # tolerated duplicate paths. The same rows drive the availability guard and
    # tombstoning, avoiding two additional videos queries.
    existing_videos = list(s.scalars(
        select(Video).where(Video.source_id == src.id).order_by(Video.id)
    ))
    existing_by_path: dict[str, Video] = {}
    for video in existing_videos:
        existing_by_path.setdefault(video.abs_path, video)
    existing = sum(not video.deleted for video in existing_videos)

    seen: set[str] = set()  # abs_paths seen in this walk
    n = 0
    found_any = False
    walk_errors = WalkErrors()  # unreadable dirs/entries → the walk is PARTIAL
    # Out-slot for the wrapper (mutated in place by discovery): the warning
    # must be logged AFTER the scan commits — log_event on this connection would
    # commit the open scan transaction, and on a second connection it would block
    # on legacy database's single-writer lock.
    _scan_body._walk_errors = walk_errors  # type: ignore[attr-defined]
    last_beat = time.monotonic()
    job_id = getattr(_scan_body, "_job_id", None)  # set by the wrapper for heartbeat
    conn = getattr(_scan_body, "_conn", None)
    for discovered in discover_video_entries(
        root, errors=walk_errors, workers=SCAN_WORKERS,
    ):
        found_any = True
        v, needs = upsert_video(
            s,
            src.id,
            discovered.path,
            stat_result=discovered.stat,
            existing_by_path=existing_by_path,
        )
        seen.add(v.abs_path)
        n += 1
        # Enqueue processing only for new/changed videos or ones still pending —
        # and only if no PROBE/HASH_VIDEO for this video is already queued or
        # running (a second rescan racing the first would otherwise double-run
        # the whole downstream pipeline). Unchanged existing videos (needs=False,
        # status≠pending) are left alone — their real content_hash is preserved;
        # they must NOT be re-hashed/re-probed.
        if needs or v.status == VideoStatus.PENDING.value:
            q.enqueue_unless_pending(s, JobType.PROBE, {"video_id": v.id}, priority=10)
            q.enqueue_unless_pending(s, JobType.HASH_VIDEO, {"video_id": v.id}, priority=200)
        if conn is not None and time.monotonic() - last_beat > 60:
            # Heartbeat the job lease (on the raw connection) so a long scan is not
            # reclaimed mid-walk. Unlike master, the scan no longer holds a
            # txn-scoped PG advisory lock (the source_ops claim — committed BEFORE
            # this body runs — is the serialization mechanism), so renewing here is
            # safe and does not release any mutual-exclusion lock.
            q.renew_lease(conn, job_id)
            last_beat = time.monotonic()

    if not found_any and existing:
        # Guard 2 — populated source yielded nothing → almost certainly an
        # offline/empty mount, not a real mass-deletion. Do NOT tombstone.
        raise _SourceUnavailable(
            "source yielded 0 files but has existing videos — skipping tombstone "
            "(likely offline mount)")

    if not walk_errors:
        tombstone_missing(s, src.id, seen, existing_videos=existing_videos)
    # else: partial walk (e.g. a transient SMB hiccup on one subdirectory) —
    # videos under the unreadable subtree are "unseen", not deleted; tombstoning
    # would mark live videos deleted. Keep the upserts, skip tombstone_missing;
    # the next clean scan tombstones. The wrapper logs the warning after commit.
    src.last_scanned_at = datetime.now(timezone.utc)
    return n


# --- src.status vs op-state reconciliation -----------------------------------
# DECISION: the source_ops state engine (`sources.status`) is the SINGLE source of
# truth for a source's lifecycle. ``claim(SCAN)`` writes "scanning"; ``release_to_idle``
# writes "idle". ``_scan_body`` therefore does NOT write the idle/scanning status —
# it only does work and stamps last_scanned_at. master's pre-port code wrote
# src.status="idle"/"scanning" directly AND (later) gained the op engine; keeping both
# would have them fighting. The one status outside the op-state machine is the TERMINAL
# "unavailable" (an offline mount): _scan_body raises _SourceUnavailable and the wrapper
# parks the row at "unavailable" + clears op fields (no release-to-idle), so a re-scan
# can re-claim from there. master's PG advisory-lock scan↔purge mutual exclusion is
# REMOVED — the state engine (a SCANNING claim refuses concurrent ops) supersedes it.


@register(JobType.SCAN_SOURCE)
def scan_source(payload, ctx):
    """Serialized through source_ops. A scan claims SCANNING from IDLE, runs the
    scan body, and releases; while the source is busy with a CONFLICTING op (delete
    or the destructive REBUILD_PURGING phase, or another scan already running) it
    NO-OPS so it never double-processes or races a purge. During a rebuild's own
    rescan (REBUILD_RESCANNING) it runs the scan body WITHOUT claiming — the rebuild
    op already owns the source's lease, and the scan is that op's sub-step."""
    source_id = payload["source_id"]
    worker_id = ctx.get("worker_id")
    job_id = ctx.get("job_id")
    conn = ctx["conn"]

    with Session(bind=conn) as s:
        try:
            state, _ = source_ops.current_op(s, source_id)
        except ValueError:
            # Source was deleted before this scan ran — nothing to do.
            log_event(conn, "scan_source", f"source {source_id} gone; no-op",
                      job_id=job_id)
            return

        if state == source_ops.SourceState.REBUILD_RESCANNING:
            # The rebuild orchestrator owns the op; run the rescan sub-step in place
            # without claiming/releasing the source.
            try:
                n, walk_errs = _run_scan_body(s, source_id, conn=conn, job_id=job_id)
            except _SourceUnavailable as exc:
                # Don't tombstone or hijack the rebuild op; just record + leave it
                # for the orchestrator's next poll.
                s.rollback()
                log_event(conn, "scan_source", exc.reason, job_id=job_id)
                return
            s.commit()
            _log_walk_errors(conn, walk_errs, job_id)
            log_event(conn, "scan_source",
                      f"discovered {n} video(s) (rebuild rescan)", job_id=job_id)
            return

        if state not in source_ops.NON_BUSY_STATES:
            # DELETING / REBUILD_PURGING / SCANNING -> a conflicting op holds the
            # source. Defer (no-op); a re-enqueued scan after release picks it up.
            # IDLE and UNAVAILABLE are non-busy: both fall through to a claim so a
            # rescan can recover an offline-mount (UNAVAILABLE) source (C3).
            log_event(conn, "scan_source",
                      f"source {source_id} busy ({state.value}); deferred",
                      job_id=job_id)
            return

        # IDLE / UNAVAILABLE -> claim SCANNING via the engine, run, release. The
        # claim attempts both non-busy states, so an UNAVAILABLE source recovers:
        # a successful scan releases it to IDLE; if still unreadable it re-parks at
        # UNAVAILABLE below. A None worker_id
        # would claim with op_worker_id=NULL, and release_to_idle's
        # `WHERE op_worker_id=:wid` guard would then never match -> the source wedges
        # in SCANNING. Refuse it before claiming. The claim commits so it is durable
        # and the guard serializes concurrent claimers.
        if worker_id is None:
            raise ValueError("scan_source requires a non-None worker_id to claim")
        if not source_ops.claim(s, source_id, source_ops.SourceEvent.SCAN,
                                worker_id=worker_id, job_id=job_id,
                                lease_seconds=SCAN_LEASE_SECONDS):
            # Lost the race to another worker's claim — defer.
            s.commit()
            log_event(conn, "scan_source",
                      f"source {source_id} claim lost; deferred", job_id=job_id)
            return
        s.commit()

    # Scan in a fresh transaction so the claim is durably committed first. On legacy database
    # one connection is ONE transaction, so the scan session MUST be fully rolled
    # back + closed before the release session (same connection) runs — otherwise
    # committing the release would flush the failed scan's uncommitted partial
    # writes. We therefore release in code that runs only AFTER the scan session has
    # exited its `with` (committed on success, rolled back on error/unavailable).
    scan_error: Exception | None = None
    unavailable: _SourceUnavailable | None = None
    n = 0
    walk_errs: list[str] = []
    try:
        with Session(bind=conn) as s:
            try:
                n, walk_errs = _run_scan_body(s, source_id, conn=conn, job_id=job_id)
                s.commit()
            except _SourceUnavailable as exc:
                # Offline mount / mass-tombstone guard tripped: discard any partial
                # work, then park the source at the terminal "unavailable" status
                # below (NOT release-to-idle), so it isn't mistaken for healthy-idle.
                s.rollback()
                unavailable = exc
            except Exception:
                # Discard the failed scan's partial writes BEFORE the release runs
                # (the engine release must not commit them on this shared conn).
                s.rollback()
                raise
    except Exception as exc:  # noqa: BLE001 — recorded, re-raised after release
        scan_error = exc

    if unavailable is not None:
        # Park at terminal "unavailable" + clear op fields (only if we still own it),
        # so a later re-scan can re-claim from there. This is the ONE status outside
        # the op-state machine (see the reconciliation note above).
        with Session(bind=conn) as us:
            us.execute(
                Source.__table__.update()
                .where(Source.id == source_id, Source.op_worker_id == worker_id)
                .values(status="unavailable", op_worker_id=None,
                        op_lease_until=None, op_job_id=None))
            us.commit()
        log_event(conn, "scan_source", unavailable.reason, job_id=job_id)
        return

    # Always release the SCANNING claim we own (even on error) so a failed scan
    # doesn't wedge the source; the job itself still fails via run_once below. The
    # scan session is fully closed here, so this commit is on a clean transaction.
    with Session(bind=conn) as rs:
        source_ops.release_to_idle(rs, source_id, worker_id=worker_id)
        rs.commit()

    if scan_error is not None:
        raise scan_error
    _log_walk_errors(conn, walk_errs, job_id)
    log_event(conn, "scan_source", f"discovered {n} video(s)", job_id=job_id)


def _log_walk_errors(conn, walk_errors: list[str], job_id) -> None:
    """Surface a PARTIAL walk (the scan body skipped tombstoning) in the activity
    log. Called only after the scan session has committed — log_event commits."""
    if walk_errors:
        total = getattr(walk_errors, "total", len(walk_errors))
        dropped = getattr(walk_errors, "dropped", 0)
        dropped_note = f"; {dropped} additional error(s) omitted" if dropped else ""
        log_event(conn, "scan_source",
                  f"walk had {total} unreadable dir(s)/entr(ies){dropped_note}; "
                  f"skipping tombstone for this scan (first: {walk_errors[0]})",
                  level="warning", job_id=job_id)


def _run_scan_body(s: Session, source_id: int, *, conn, job_id) -> tuple[int, list[str]]:
    """Thin shim that hands the connection + job_id to ``_scan_body`` for its lease
    heartbeat without widening the body's signature (tests monkeypatch the
    two-arg ``_scan_body(s, source_id)`` directly, so we keep that signature pure
    and stash the heartbeat handles as attributes for the duration of the call).
    Returns ``(count, walk_errors)`` — a non-empty ``walk_errors`` means the walk
    was PARTIAL and the body skipped tombstoning; the caller logs it after commit."""
    _scan_body._conn = conn  # type: ignore[attr-defined]
    _scan_body._job_id = job_id  # type: ignore[attr-defined]
    _scan_body._walk_errors = []  # type: ignore[attr-defined]
    try:
        n = _scan_body(s, source_id)
        return n, (getattr(_scan_body, "_walk_errors", None) or [])
    finally:
        _scan_body._conn = None  # type: ignore[attr-defined]
        _scan_body._job_id = None  # type: ignore[attr-defined]
        _scan_body._walk_errors = []  # type: ignore[attr-defined]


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
        # Priority 40 > DETECT_FACES' 30: a sampled video's detection outranks
        # further sampling, so the pipeline runs depth-first per video (GPU
        # detection overlaps CPU sampling) instead of draining each stage as a
        # library-wide wave.
        q.enqueue(s, JobType.SAMPLE_FRAMES, {"video_id": v.id}, priority=40)


@register(JobType.SAMPLE_FRAMES)
def sample_frames_video(payload, ctx):
    with _video_txn(ctx, payload["video_id"]) as (s, v):
        # Idempotent under re-run (mtime rescan resets the video to PENDING; a
        # crash between the handler commit and q.complete replays the job):
        # clear this video's prior frame rows in the same transaction, mirroring
        # detect_faces' delete-before-insert.
        #
        # Clear the video's derived face data FIRST, in FK-safe order (mirroring
        # sources/purge): face_constraints reference faces, faces reference
        # detection_frames. On a rescan of an already-processed video the prior
        # DETECT_FACES run left Face rows (and any manual CANNOT face_constraints)
        # whose FKs point at these rows; deleting a parent while a child still
        # references it violates the FK (PostgreSQL foreign-key enforcement / Postgres RESTRICT)
        # and would leave the video FAILED. The faces are regenerated by the
        # DETECT_FACES job re-enqueued below (with fresh ids, so the stale
        # constraints could not survive anyway), so clearing them here is correct.
        face_ids = select(Face.id).where(Face.video_id == v.id).scalar_subquery()
        s.execute(delete(FaceConstraint).where(
            FaceConstraint.face_a.in_(face_ids) | FaceConstraint.face_b.in_(face_ids)))
        s.execute(delete(Face).where(Face.video_id == v.id))
        s.execute(delete(PreviewFrame).where(PreviewFrame.video_id == v.id))
        s.execute(delete(DetectionFrame).where(DetectionFrame.video_id == v.id))
        dur = v.duration or 2.0
        for ts, sha in frames_mod.sample_preview_frames(Path(v.abs_path), dur, PREVIEW_FRAME_COUNT, DATA_DIR):
            s.add(PreviewFrame(video_id=v.id, ts_seconds=ts, image_sha=sha))
        for ts, sha in frames_mod.sample_detection_frames(Path(v.abs_path), dur, DATA_DIR):
            s.add(DetectionFrame(video_id=v.id, ts_seconds=ts, image_sha=sha))
        # Frames sampled; hand off to face detection (Plan 2a).
        v.status = VideoStatus.DETECTING.value
        q.enqueue(s, JobType.DETECT_FACES, {"video_id": v.id}, priority=30)  # outranks SAMPLE_FRAMES (40): depth-first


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
