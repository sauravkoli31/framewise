import logging

from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.exc import DataError

from framewise.api.deps import get_engine
from framewise.config import get_settings
from framewise.contracts.enums import JobType, VideoStatus
from framewise.contracts.envelope import error, ok
from framewise.db.models import Source, Video
from framewise.db.session import make_session_factory
from framewise.jobs import queue as q
from framewise.jobs.sql import payload_int_match
from framewise.sources import source_ops
from framewise.sources.artifact_gc import reclaim_artifact_candidates
from framewise.sources.purge import (
    purge_source_derived,
    source_artifact_candidates,
)
from framewise.sources.service import SourceError, add_source, list_sources

router = APIRouter()
logger = logging.getLogger(__name__)

# Lease for the synchronous DELETE's DELETING claim. The delete runs to completion
# in the request, but the lease lets the stale-op reclaim free a source whose
# request died mid-delete (the chunked purge is resumable). A big purge can outrun
# any fixed lease, so the route renews it on EVERY purge chunk (see
# _renew_deleting_or_abort) — the reclaim only fires if the request truly died.
_DELETE_LEASE_SECONDS = 600


class _DeleteClaimLost(Exception):
    """Raised mid-purge when this request no longer owns the DELETING op (the
    stale-op reclaim reset it, or an operator force-cleared it). The route MUST
    stop deleting immediately — whoever owns the source now is the only writer."""


def _renew_deleting_or_abort(session, source_id: int, worker_id: str) -> None:
    """Re-assert ownership of the DELETING op and renew its lease via the
    own-or-unowned CAS, committing promptly (mirrors rebuild_handler's per-chunk
    fence). Raises ``_DeleteClaimLost`` if the claim is gone — the purge aborts
    within ONE chunk instead of racing a concurrent scan/rebuild that a mid-purge
    reclaim may have let in."""
    won = source_ops.try_transition(
        session, source_id, source_ops.SourceState.DELETING,
        source_ops.SourceState.DELETING,
        worker_id=worker_id, job_id=None,
        lease_seconds=_DELETE_LEASE_SECONDS)
    session.commit()
    if not won:
        raise _DeleteClaimLost(source_id)


class SourceOut(BaseModel):
    id: int
    label: str
    root_path: str
    type: str
    status: str


class SourceEnvelope(BaseModel):
    ok: bool
    data: SourceOut


class SourceListData(BaseModel):
    items: list[SourceOut]


class SourceListEnvelope(BaseModel):
    ok: bool
    data: SourceListData


def _out(src) -> dict:
    return {"id": src.id, "label": src.label, "root_path": src.root_path,
            "type": src.type, "status": src.status}


@router.get("/sources", response_model=SourceListEnvelope)
def get_sources():
    Session = make_session_factory(get_engine())
    with Session() as s:
        return ok({"items": [_out(x) for x in list_sources(s)]})


@router.post("/sources", response_model=SourceEnvelope,
             responses={400: {"description": "Invalid source path"}})
def post_source(sub_path: str = Body(..., embed=True),
                label: str = Body(..., embed=True)):
    roots = get_settings().source_roots
    Session = make_session_factory(get_engine())
    with Session() as s:
        try:
            src = add_source(s, sub_path, label, roots=roots)
            # Auto-start processing: enqueue an initial scan so the worker
            # discovers + processes the source's videos without a manual rescan.
            # Coalesced so it routes through the same single-scan path as a manual
            # rescan; the scan_source handler then serializes via source_ops.
            # Source-scoped (I4) so it never collapses against another source's scan.
            q.enqueue_coalesced(s, JobType.SCAN_SOURCE, {"source_id": src.id},
                                priority=5, scope_source_id=src.id)
            s.commit()
            return ok(_out(src))
        except SourceError as exc:
            return JSONResponse(error("invalid_source", str(exc)), status_code=400)


@router.post("/sources/{source_id}/rescan",
             responses={404: {"description": "Source not found"}})
def rescan(source_id: int):
    """Incremental rescan: pick up newly added files and tombstone deleted ones.
    Non-destructive — keeps existing videos' metadata/faces (the SCAN_SOURCE
    handler upserts new files and marks missing ones deleted)."""
    Session = make_session_factory(get_engine())
    with Session() as s:
        # A source id outside legacy database's 64-bit INTEGER range can't exist; treat
        # any lookup that can't resolve to a row as not-found rather than 500.
        try:
            found = s.get(Source, source_id) is not None
        except (OverflowError, ValueError, DataError):
            found = False
        if not found:
            return JSONResponse(error("source_not_found", "no such source"),
                                status_code=404)
        # Coalesce: collapse a burst of rescan requests into a single queued scan;
        # the scan_source handler serializes the actual run via source_ops.
        # Source-scoped (I4) so a queued scan for source A never drops source B's.
        q.enqueue_coalesced(s, JobType.SCAN_SOURCE, {"source_id": source_id},
                            priority=5, scope_source_id=source_id)
        s.commit()
    return ok({"queued": True})


@router.post("/sources/{source_id}/force-clear",
             responses={404: {"description": "Source not found"}})
def force_clear_source(source_id: int):
    """Operator wedge-breaker (§P1.1/§P1.10): unconditionally reset a source's op
    back to IDLE and null its op fields, regardless of lease or live job. Recovers a
    source stuck in a rebuild state (e.g. REBUILD_RESCANNING that can't release
    because a video is parked on a down remote). 404 on a bad/unknown id."""
    Session = make_session_factory(get_engine())
    with Session() as s:
        # An id outside the column's integer range can't resolve -> 404, not 500.
        try:
            found = s.get(Source, source_id) is not None
        except (OverflowError, ValueError, DataError):
            found = False
        if not found:
            return JSONResponse(error("source_not_found", "no such source"),
                                status_code=404)
        source_ops.force_clear(s, source_id)
        s.commit()
    return ok({"cleared": True})


@router.delete("/sources/{source_id}",
               responses={404: {"description": "Source not found"},
                          409: {"description": "Source busy"}})
def delete_source(source_id: int):
    """Delete a source: claim DELETING through the state engine (so it serializes
    against scan/rebuild/another delete), purge its derived rows set-based +
    chunked, then remove the Source row. A source busy with another op refuses
    with 409 source_busy (its in-flight op_job_id is returned for coalescing)."""
    Session = make_session_factory(get_engine())
    with Session() as s:
        # A source id outside the column's integer range can't exist -> 404.
        try:
            found = s.get(Source, source_id) is not None
        except (OverflowError, ValueError, DataError):
            found = False
        if not found:
            return JSONResponse(error("source_not_found", "no such source"),
                                status_code=404)

        # Claim DELETING via the engine (IDLE->DELETING). If it's busy with any
        # other op, refuse — do NOT delete under someone else's lease.
        worker_id = f"api-delete-{source_id}"
        if not source_ops.claim(s, source_id, source_ops.SourceEvent.DELETE,
                                worker_id=worker_id, job_id=None,
                                lease_seconds=_DELETE_LEASE_SECONDS):
            s.commit()
            state, op_job_id = source_ops.current_op(s, source_id)
            return JSONResponse(
                error("source_busy",
                      f"source is busy ({state.value}); try again when idle"),
                status_code=409)
        s.commit()

    # Purge derived rows (chunked, set-based, commits per chunk), then delete the
    # Source row. The DELETING claim fences this against a concurrent scan/rebuild,
    # but a big purge outruns the fixed lease — the per-chunk on_chunk callback
    # re-asserts/renews the claim after every committed chunk (the same
    # own-or-unowned CAS fence rebuild_handler uses), so reclaim_stale_ops never
    # frees the source mid-purge unless this request actually died.
    with Session() as s:
        try:
            artifact_candidates = source_artifact_candidates(s, source_id)
            purge_source_derived(
                s, source_id,
                on_chunk=lambda: _renew_deleting_or_abort(s, source_id, worker_id))
            # Final fence before the destructive terminus: still ours?
            _renew_deleting_or_abort(s, source_id, worker_id)
            s.execute(Source.__table__.delete().where(Source.id == source_id))
            s.commit()
            try:
                cleanup = reclaim_artifact_candidates(
                    s, get_settings().data_dir, artifact_candidates
                )
                s.commit()
            except Exception:  # noqa: BLE001 — row deletion succeeded; GC retries
                s.rollback()
                logger.exception(
                    "source %s deleted but immediate artifact cleanup failed; "
                    "periodic GC will retry", source_id
                )
                cleanup = {"unlinked": 0, "failed": 0,
                           "skipped": "cleanup_error"}
        except _DeleteClaimLost:
            # Lost the op mid-purge (reclaimed/force-cleared). The committed
            # prefix is consistent; whoever owns the source now is the writer.
            return JSONResponse(
                error("delete_conflict",
                      "delete lost its claim mid-purge (op reclaimed or "
                      "force-cleared); no further rows were deleted — retry"),
                status_code=409)
    return ok({
        "deleted": True,
        "artifacts_reclaimed": cleanup["unlinked"],
        "artifact_cleanup_deferred": (
            cleanup.get("skipped") is not None or cleanup.get("failed", 0) > 0
        ),
    })


def _detection_parked_on_ml(s, source_id: int) -> bool:
    """True iff this source's rescan is stalled waiting on a (down) remote ML: at
    least one live (non-deleted) video is parked in DETECTING AND a DETECT_FACES job
    for it sits QUEUED but not progressing. That is the shape a remote outage leaves —
    the worker excludes DETECT_FACES while the remote is down, so the job stays queued
    and the video stays DETECTING — and it's the only ML-pause signal cleanly derivable
    from the DB (the worker's in-process RemoteHealth flag isn't visible to the API).

    Derived set-based: the source's DETECTING (live) video ids, intersected against
    queued DETECT_FACES jobs whose JSON payload ``video_id`` is one of them. The id
    list is small (only DETECTING videos) and inlined as ints (no bound-var risk)."""
    detecting_ids = [v for (v,) in s.execute(
        select(Video.id).where(
            Video.source_id == source_id,
            Video.deleted == False,  # noqa: E712 — SQL boolean
            Video.status == VideoStatus.DETECTING.value)).all()]
    if not detecting_ids:
        return False
    id_list = ", ".join(str(int(v)) for v in detecting_ids)  # ints, safe to inline
    probe = payload_int_match("video_id", f"IN ({id_list})")
    parked = s.execute(text(
        f"SELECT 1 FROM jobs WHERE type=:t AND status='queued' AND ({probe}) LIMIT 1"),
        {"t": JobType.DETECT_FACES.value}).first()
    return parked is not None


@router.get("/sources/{source_id}/rebuild",
            responses={404: {"description": "Source not found"}})
def rebuild_progress(source_id: int):
    """Rebuild progress for the UI to poll while an async rebuild runs.

    Read-only: derives everything from ``Source.status`` (the source_ops state) and a
    single ``GROUP BY status`` over the source's videos. ``paused_reason`` is
    ``"waiting on ML"`` when a rescanning source's detection is parked on a down remote
    (see :func:`_detection_parked_on_ml`), else null. 404 on a bad/unknown id."""
    Session = make_session_factory(get_engine())
    with Session() as s:
        # An id outside the column's integer range can't resolve -> 404, not 500.
        try:
            src = s.get(Source, source_id)
        except (OverflowError, ValueError, DataError):
            src = None
        if src is None:
            return JSONResponse(error("source_not_found", "no such source"),
                                status_code=404)

        # One GROUP BY status over the source's videos — O(distinct statuses), not
        # one query per status. ready == VideoStatus.READY.
        counts = dict(s.execute(
            select(Video.status, func.count())
            .where(Video.source_id == source_id)
            .group_by(Video.status)).all())
        videos_total = sum(counts.values())
        videos_ready = counts.get(VideoStatus.READY.value, 0)

        # Only meaningful during the rescan phase (purge does no detection); compute
        # the ML-pause signal only then so the probe query is skipped otherwise.
        paused_reason = None
        if (src.status == source_ops.SourceState.REBUILD_RESCANNING.value
                and _detection_parked_on_ml(s, source_id)):
            paused_reason = "waiting on ML"

        return ok({
            "status": src.status,
            "op_job_id": src.op_job_id,
            "videos_total": videos_total,
            "videos_ready": videos_ready,
            "paused_reason": paused_reason,
        })


class RebuildBody(BaseModel):
    # Defaults make a missing/blank field a typed 400 (confirm_required / bad mode)
    # rather than a 422 validation error — the gate is part of the contract.
    mode: str = "rescan"
    confirm: str = ""


# The async rebuild orchestrator self-leases on every claim; the API only needs a
# short initial lease to fence the IDLE->REBUILD_PURGING claim until the worker
# picks up the job (the stale-op reclaim then unfences a stuck claim).
_REBUILD_LEASE_SECONDS = 300
_REBUILD_CONFIRM = "REBUILD"


@router.post("/sources/{source_id}/rebuild",
             responses={400: {"description": "Confirmation required"},
                        404: {"description": "Source not found"}})
def rebuild(source_id: int, body: RebuildBody = Body(default_factory=RebuildBody)):
    """Async rebuild: typed-confirm gate, then claim a non-busy source into
    REBUILD_PURGING through the state engine (from IDLE *or* UNAVAILABLE — an
    offline-mount source stays rebuildable, C3) and enqueue the ``REBUILD_SOURCE``
    orchestrator (202). A source already busy (rebuilding or any other op) COALESCES —
    its in-flight op_job_id is returned (200, ``already=true``) and no second job is
    queued. 404 on a bad id.

    Destructive (the typed confirm gates it); the purge/rescan run asynchronously in
    the worker — poll ``GET /sources/{id}/rebuild`` for progress."""
    # Typed confirm gate — refuse anything but the exact token. Cheap, no DB.
    if body.confirm != _REBUILD_CONFIRM:
        return JSONResponse(
            error("confirm_required",
                  f"rebuild is destructive; resend with confirm=\"{_REBUILD_CONFIRM}\""),
            status_code=400)

    Session = make_session_factory(get_engine())
    with Session() as s:
        # An id outside the column's integer range can't resolve -> 404, not 500.
        try:
            found = s.get(Source, source_id) is not None
        except (OverflowError, ValueError, DataError):
            found = False
        if not found:
            return JSONResponse(error("source_not_found", "no such source"),
                                status_code=404)

        # Claim REBUILD via the engine — the same non-busy claim scan/delete use, so
        # it wins from EITHER non-busy state: IDLE (healthy) or UNAVAILABLE
        # (offline-mount parking). The transition table allows UNAVAILABLE->
        # REBUILD_PURGING (C3) precisely so a wedged/offline source isn't permanently
        # un-rebuildable; an IDLE-only claim would silently coalesce it to a no-op.
        # If unclaimable, the source is BUSY (a rebuild already running, or a
        # scan/delete in flight) -> COALESCE: return its in-flight op_job_id, enqueue
        # nothing.
        worker_id = f"api-rebuild-{source_id}"
        claimed = source_ops.claim(
            s, source_id, source_ops.SourceEvent.REBUILD,
            worker_id=worker_id, job_id=None,
            lease_seconds=_REBUILD_LEASE_SECONDS)
        if not claimed:
            s.commit()
            _, op_job_id = source_ops.current_op(s, source_id)
            return ok({"job_id": op_job_id, "already": True})

        # Won the claim. Enqueue the orchestrator, then record its id as op_job_id
        # via the own-or-unowned CAS (we still own the op) so progress/coalesce can
        # reference it. Single committed unit: claim + enqueue + op_job_id together.
        job = q.enqueue(s, JobType.REBUILD_SOURCE,
                        {"source_id": source_id, "mode": "rescan"}, priority=5)
        # q.enqueue already flushes (assigning job.id) — no extra flush needed.
        source_ops.try_transition(
            s, source_id, source_ops.SourceState.REBUILD_PURGING,
            source_ops.SourceState.REBUILD_PURGING,
            worker_id=worker_id, job_id=job.id,
            lease_seconds=_REBUILD_LEASE_SECONDS)
        s.commit()
        return JSONResponse(
            ok({"job_id": job.id, "status": "rebuild_purging"}), status_code=202)
