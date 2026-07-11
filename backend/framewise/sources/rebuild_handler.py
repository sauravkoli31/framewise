"""Async, resume-by-state rebuild orchestrator (§P1.2, Task 9).

``REBUILD_SOURCE`` is a phase-decomposed worker job whose ONLY durable input is
the persisted ``Source.status`` (the ``source_ops`` state). Each claim does a
short, bounded slice of work and re-enqueues itself, so:

  * **Resume-by-state** — a crash mid-rebuild leaves a consistent prefix (the
    chunked purge commits per chunk; the state column records the phase). A fresh
    claim reads ``source_ops.current_op`` and continues from exactly that phase;
    no in-memory progress is needed.

  * **Lease fence** — every commit re-asserts ownership and renews the lease via
    ``try_transition(REBUILD_PURGING -> REBUILD_PURGING, worker_id=me)`` (the
    own-or-unowned CAS). If that returns False this worker has LOST the op (a
    reclaim handed it to someone else, or an operator force-cleared it); the
    handler ABORTS IMMEDIATELY without deleting anything more — the new owner is
    the only writer.

  * **Bounded work** — a tick purges at most ``MAX_PROGRESS_PER_TICK`` table
    slices then re-enqueues, keeping each claim well under the job lease (so a
    huge library can't park a single claim past its lease and get reclaimed
    mid-flight).

Phases:
  REBUILD_PURGING    -> run a bounded purge slice; when the source has no derived
                        rows left, transition to REBUILD_RESCANNING, reset the
                        source's remaining videos to PENDING, enqueue SCAN_SOURCE,
                        and re-enqueue self.
  REBUILD_RESCANNING -> if every non-deleted video is in a TERMINAL state (READY or
                        FAILED — no live video still in-flight), release to IDLE
                        (rebuild done, possibly with failures); else re-enqueue self
                        (a bounded, backed-off poll — see RESCAN_POLL note below).

``RemoteUnavailable`` from any downstream propagates so ``worker.loop`` releases
the job unpenalized; the state stays put and the next claim renews the lease.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from framewise.contracts.enums import JobType, VideoStatus
from framewise.db.models import Video
from framewise.jobs import queue as q
from framewise.jobs.logs import log_event
from framewise.sources import source_ops
from framewise.sources.purge import purge_source_derived
from framewise.worker.registry import register


# Injection seams (monkeypatched in tests) so the rescan back-off is deterministic.
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _sleep(seconds: float) -> None:
    time.sleep(seconds)

# Each rebuild job is leased like any other job (DEFAULT_LEASE_SECONDS, ~20m). We
# renew that fence on the source op with a comfortably-shorter lease so a stalled
# claim is reclaimable well before the job lease would even matter.
OP_LEASE_SECONDS = 300

# How many purge progress callbacks one claim does before it re-enqueues itself.
# ``purge_source_derived`` fires ``on_progress`` once per table/phase (10 in FK
# order, each ALREADY chunked + committed + lease-renewed internally), so a single
# normal pass produces ~10 callbacks. The budget MUST exceed that count or a
# tick would stop before reaching the determining ``videos`` delete and the source
# would never drain (it would re-enqueue forever). 16 lets a normal source drain
# in one claim while a pathologically large one still re-enqueues after a bounded,
# lease-renewed slice. Bounding is therefore per-table (lease renewed at every
# table boundary), which is the resumable unit the chunked purge exposes.
MAX_PROGRESS_PER_TICK = 16

# Chunk size for the per-tick purge. Modest so each committed unit is small and
# the lease-renewal cadence (one per table slice) stays frequent.
PURGE_CHUNK_SIZE = 2000

# RESCAN_POLL: Phase-1 simplification. While rescanning, the orchestrator can't yet
# be woken by the per-video pipeline's terminal flip, so it polls by re-enqueuing
# itself. The job queue does NOT make a re-enqueued job invisible-until-time (there is
# no run_after column), so without a throttle a queued continuation is re-claimed and
# re-run immediately — `worker_tick` keeps returning True and the loop never idle-
# sleeps → a tight DB-hammering spin (forever, once C1's terminal-release applies).
#
# So we BACK OFF: each re-enqueued continuation carries a ``next_poll_at`` deadline
# in its payload. A tick that runs BEFORE that deadline (i.e. less than
# RESCAN_POLL_SECONDS since the last real poll) skips the videos-ready check, sleeps
# the small remaining slice, and re-enqueues the SAME deadline — so a stalled rescan
# does the actual poll (and its DB read + re-enqueue) at most ~once per interval, not
# many times a second. A later phase replaces this poll with a completion callback.
RESCAN_POLL_SECONDS = 5.0

# Priority for self-re-enqueued REBUILD_SOURCE continuation ticks. ``claim_next``
# orders by (priority, id) with NO time gating, so a continuation queued AHEAD of
# the pipeline (PROBE=10, THUMBNAIL=20, SAMPLE_FRAMES=30, DETECT_FACES=40,
# RECLUSTER=50, HASH_VIDEO=200) would be re-claimed perpetually before the very
# jobs the rescan is waiting on — with FRAMEWISE_WORKER_CONCURRENCY=1 the rebuild
# livelocks (``_all_videos_terminal`` never flips) and every other job starves.
# A continuation tick is a POLL, not work: it must sort strictly AFTER every
# pipeline job so the queue drains between ticks. The RESCAN_POLL back-off sleep
# above is still needed on top of this — on an otherwise-EMPTY queue the tick is
# the only claimable job, and without the sleep the loop would hot-spin on it.
# (The initial SCAN_SOURCE kick keeps pipeline priority — it is one-shot real
# work, not a self-re-enqueued poll.)
REBUILD_TICK_PRIORITY = 1000


class _OwnershipLost(Exception):
    """Raised to abort a purge slice the moment this worker loses the op (another
    worker owns it). Surfaces out of the handler so the loop fails/releases the
    job WITHOUT having deleted anything under a stale lease."""


class _SliceComplete(Exception):
    """Internal sentinel to stop the purge early once this tick has done its
    bounded budget of work (so the claim stays short). Caught inside the
    handler — never escapes."""


def _log_stage(session: Session, job_id: int | None, message: str,
               level: str = "info") -> None:
    """Append a ``rebuild_source`` stage-boundary JobLog row THROUGH the session and
    commit it, so Activity can surface the rebuild phase.

    Unlike ``log_event(conn, …)`` (which commits the RAW connection — fine at a
    terminal boundary but corrupting if more session work follows, because it ends the
    connection-level txn the session is mid-transaction on), this writes via the
    session and commits the session, keeping the txn bookkeeping consistent so a
    following ``purge_source_derived`` starts on a clean transaction. Best-effort —
    telemetry must never break a rebuild tick."""
    from datetime import datetime, timezone

    from sqlalchemy import text
    try:
        session.execute(text(
            "INSERT INTO job_logs (job_id, video_id, kind, level, message, created_at) "
            "VALUES (:j, NULL, 'rebuild_source', :l, :m, :t)"),
            {"j": job_id, "l": level, "m": message,
             "t": datetime.now(timezone.utc).isoformat()})
        session.commit()
    except Exception:  # noqa: BLE001 - telemetry must not break a tick
        session.rollback()


# A video is "done" (the rescan has nothing left to do for it) once it reaches a
# TERMINAL status. READY is the success terminus; FAILED is the terminal-with-error
# terminus — the pipeline marks a video FAILED (and never flips it back to READY) on
# an unrecoverable error, so demanding EVERY video be READY would wedge the source
# forever on a single bad file (re-enqueuing on every tick, which also disables GC
# library-wide via skip-while-busy). Every OTHER status (PENDING/PROBING/…/DETECTING/
# CLUSTERING) is still in-flight. A remote-ML outage parks a video mid-DETECTING
# (RemoteUnavailable leaves the status untouched, resumable), so DETECTING is NOT
# terminal — the source keeps polling until the remote recovers.
_TERMINAL_STATUSES = frozenset({VideoStatus.READY.value, VideoStatus.FAILED.value})


def _all_videos_terminal(session: Session, source_id: int) -> bool:
    """True iff every non-deleted video of the source is in a TERMINAL state
    (READY or FAILED) — i.e. no live video is still in-flight, so the rebuild's
    rescan is done (possibly with failures) and the op can release to IDLE.

    Deleted (tombstoned) videos are excluded: a parked-then-tombstoned video is no
    longer part of the live library and must not block the release. An empty live
    set (no videos discovered, or all tombstoned) is treated as "nothing left to do"
    so an empty source releases instead of hanging."""
    statuses = [s for (s,) in session.execute(
        select(Video.status).where(
            Video.source_id == source_id,
            Video.deleted == False))  # noqa: E712 — SQL boolean, not Python `is`
        .all()]
    if not statuses:
        return True
    return all(s in _TERMINAL_STATUSES for s in statuses)


@register(JobType.REBUILD_SOURCE)
def rebuild_source(payload: dict, ctx: dict) -> None:
    """Resume-by-state rebuild tick. Dispatches on the persisted source state."""
    source_id = payload["source_id"]
    worker_id = ctx["worker_id"]
    job_id = ctx.get("job_id")
    conn = ctx["conn"]

    # A None worker_id would write op_worker_id=NULL on every claim/renew, and the
    # own-or-unowned CAS + release_to_idle guards (`WHERE op_worker_id=:wid`) would
    # then silently fail to match -> a wedged source. Refuse it up front.
    if worker_id is None:
        raise ValueError("rebuild_source requires a non-None worker_id")

    with Session(bind=conn) as session:
        try:
            state, _ = source_ops.current_op(session, source_id)
        except ValueError:
            # Source was deleted before this queued tick ran — nothing to rebuild.
            # No-op gracefully (mirror scan_source) instead of failing the job.
            log_event(conn, "rebuild_source", f"source {source_id} gone; no-op",
                      job_id=job_id)
            return

        if state == source_ops.SourceState.REBUILD_PURGING:
            _tick_purging(session, source_id, worker_id=worker_id, job_id=job_id,
                          conn=conn)
        elif state == source_ops.SourceState.REBUILD_RESCANNING:
            _tick_rescanning(session, source_id, worker_id=worker_id,
                             job_id=job_id, conn=conn, payload=payload)
        else:
            # IDLE / SCANNING / DELETING: nothing for the rebuild orchestrator to
            # do (it was reclaimed/cancelled or the rebuild already finished).
            log_event(conn, "rebuild_source",
                      f"source {source_id} not in a rebuild state ({state.value}); "
                      "no-op", job_id=job_id)


def _renew_or_lose(session: Session, source_id: int, *, worker_id: str | None,
                   job_id: int | None) -> None:
    """Re-assert ownership of the REBUILD_PURGING op and renew the lease via the
    own-or-unowned CAS, committing promptly (the guard's cross-process
    correctness needs the lock released). Raises ``_OwnershipLost`` if a different
    worker now owns the op — the caller MUST stop without deleting more."""
    won = source_ops.try_transition(
        session, source_id, source_ops.SourceState.REBUILD_PURGING,
        source_ops.SourceState.REBUILD_PURGING,
        worker_id=worker_id, job_id=job_id, lease_seconds=OP_LEASE_SECONDS)
    session.commit()
    if not won:
        raise _OwnershipLost(source_id)


def _source_drained(session: Session, source_id: int) -> bool:
    """True iff the source has no derived Video rows left. Faces/frames are FK-
    ordered to delete before videos, so an empty video set means the purge has
    fully drained (the same predicate the purge uses for ``PurgeResult.done``)."""
    return session.execute(
        select(Video.id).where(Video.source_id == source_id).limit(1)
    ).first() is None


def _tick_purging(session: Session, source_id: int, *, worker_id: str | None,
                  job_id: int | None, conn) -> None:
    # Assert ownership + renew the lease BEFORE touching any data. If we don't own
    # the op (another worker took it after a reclaim), abort without deleting.
    _renew_or_lose(session, source_id, worker_id=worker_id, job_id=job_id)

    # Already drained (a prior tick finished the purge but crashed before the
    # transition, or the source had no derived data)? Skip straight to the
    # transition rather than spinning empty purge slices forever.
    if not _source_drained(session, source_id):
        # Stage boundary (SNAPSHOT/PURGE): the first purge slice of this claim is
        # about to delete derived rows — log it with the source id so Activity shows
        # the rebuild entering its purge phase. We write the log THROUGH the session
        # (not log_event(conn), which would commit the raw connection out from under
        # the session's transaction bookkeeping and break the purge's per-chunk
        # commits) and commit it on its own so the purge starts on a clean txn.
        _log_stage(session, job_id,
                   f"source {source_id} rebuild: purging derived data")
        progressed = {"n": 0}

        def _on_chunk() -> None:
            # The LOAD-BEARING per-chunk fence. Called after EVERY chunk commit,
            # BEFORE the next DELETE — re-assert ownership + renew the lease on this
            # fresh (write-lock-free) txn. If another worker took the op (a reclaim
            # handed it off), ``_renew_or_lose`` raises ``_OwnershipLost`` and the
            # purge aborts within ONE chunk, before deleting anything more under a
            # stale lease.
            _renew_or_lose(session, source_id, worker_id=worker_id, job_id=job_id)

        def _on_progress(_result) -> None:
            # Called after each TABLE's chunked deletes (already committed) — coarser
            # than the per-chunk fence above. We use it only to bound this tick's
            # work: stop early once we've spent the budget so the claim stays short.
            progressed["n"] += 1
            if progressed["n"] >= MAX_PROGRESS_PER_TICK:
                raise _SliceComplete

        try:
            purge_source_derived(
                session, source_id, chunk_size=PURGE_CHUNK_SIZE,
                on_progress=_on_progress, on_chunk=_on_chunk)
        except _SliceComplete:
            # Bounded budget reached; durable progress committed. Re-enqueue to
            # continue from the persisted REBUILD_PURGING state next claim.
            _reenqueue_self(session, source_id, job_id=job_id)
            session.commit()
            log_event(conn, "rebuild_source",
                      f"source {source_id} purge slice done; re-enqueued",
                      job_id=job_id)
            return

        # The purge ran to completion within this tick's budget. Fall through to
        # the drained check below; if anything remains (defensive) we re-enqueue.
        if not _source_drained(session, source_id):
            _reenqueue_self(session, source_id, job_id=job_id)
            session.commit()
            return

    # Purge drained: transition to RESCANNING (own-or-unowned CAS — still ours).
    moved = source_ops.try_transition(
        session, source_id, source_ops.SourceState.REBUILD_PURGING,
        source_ops.SourceState.REBUILD_RESCANNING,
        worker_id=worker_id, job_id=job_id, lease_seconds=OP_LEASE_SECONDS)
    if not moved:
        # Lost the op between the last renewal and here — abort, don't enqueue.
        session.commit()
        raise _OwnershipLost(source_id)

    # Reset any surviving videos to PENDING so the rescan reprocesses them. (The
    # purge deletes Video rows for a full rebuild, so usually none remain; this
    # keeps the contract explicit and covers a partial/edge state.)
    session.execute(
        update(Video).where(Video.source_id == source_id)
        .values(status=VideoStatus.PENDING.value, error=None))
    # Kick off the rescan, then re-enqueue ourselves to poll for completion.
    q.enqueue(session, JobType.SCAN_SOURCE, {"source_id": source_id}, priority=5)
    _reenqueue_self(session, source_id, job_id=job_id)
    session.commit()
    log_event(conn, "rebuild_source",
              f"source {source_id} purge complete -> rescanning; scan enqueued",
              job_id=job_id)


def _tick_rescanning(session: Session, source_id: int, *, worker_id: str | None,
                     job_id: int | None, conn, payload: dict | None = None) -> None:
    # POLL BACK-OFF (C2): the inbound continuation carries the deadline of the next
    # real poll. If we're called before it (the loop re-claimed the queued job almost
    # instantly), DON'T poll/churn — sleep the small remaining slice and re-enqueue
    # the SAME deadline. This caps the actual poll (DB read + re-enqueue) to ~once per
    # RESCAN_POLL_SECONDS even though the job has no run_after fence.
    now = _now()
    next_poll_at = (payload or {}).get("next_poll_at")
    if next_poll_at is not None:
        try:
            deadline = datetime.fromisoformat(next_poll_at)
        except (TypeError, ValueError):
            deadline = now  # malformed -> poll now
        if now < deadline:
            remaining = (deadline - now).total_seconds()
            # Renew the lease so the back-off wait doesn't let the op be reclaimed,
            # then re-enqueue the same deadline and sleep the remainder.
            source_ops.try_transition(
                session, source_id, source_ops.SourceState.REBUILD_RESCANNING,
                source_ops.SourceState.REBUILD_RESCANNING,
                worker_id=worker_id, job_id=job_id, lease_seconds=OP_LEASE_SECONDS)
            _reenqueue_self(session, source_id, job_id=job_id,
                            next_poll_at=next_poll_at)
            session.commit()
            if remaining > 0:
                _sleep(remaining)
            return

    if _all_videos_terminal(session, source_id):
        released = source_ops.release_to_idle(session, source_id,
                                              worker_id=worker_id)
        session.commit()
        if released:
            log_event(conn, "rebuild_source",
                      f"source {source_id} rebuild complete -> idle", job_id=job_id)
        else:
            # We don't own the op anymore (reclaimed/stolen) — leave it for the
            # owner; nothing to release.
            log_event(conn, "rebuild_source",
                      f"source {source_id} ready but op not owned; no release",
                      job_id=job_id, level="warning")
        return

    # Not all terminal yet — re-enqueue to poll (see RESCAN_POLL note). Stamp a FRESH
    # deadline RESCAN_POLL_SECONDS out so the next tick backs off until then. Renew the
    # lease so a long rescan doesn't get the op reclaimed underneath us.
    fresh_deadline = (now + timedelta(seconds=RESCAN_POLL_SECONDS)).isoformat()
    source_ops.try_transition(
        session, source_id, source_ops.SourceState.REBUILD_RESCANNING,
        source_ops.SourceState.REBUILD_RESCANNING,
        worker_id=worker_id, job_id=job_id, lease_seconds=OP_LEASE_SECONDS)
    _reenqueue_self(session, source_id, job_id=job_id, next_poll_at=fresh_deadline)
    session.commit()


def _reenqueue_self(session: Session, source_id: int, *, job_id: int | None,
                    next_poll_at: str | None = None) -> None:
    """Enqueue the next REBUILD_SOURCE tick for this source, coalescing so a tick
    never piles up more than one queued continuation. ``next_poll_at`` (an isoformat
    deadline) rides in the payload so the next rescanning tick can back off until it
    elapses instead of busy-spinning (C2)."""
    payload: dict = {"source_id": source_id, "mode": "rescan"}
    if next_poll_at is not None:
        payload["next_poll_at"] = next_poll_at
    # Source-scoped coalesce (I4): a continuation for THIS source collapses against
    # an already-queued tick for the SAME source, but never stalls another source's
    # concurrent REBUILD_SOURCE continuation.
    q.enqueue_coalesced(
        session, JobType.REBUILD_SOURCE, payload, priority=REBUILD_TICK_PRIORITY,
        scope_source_id=source_id)
