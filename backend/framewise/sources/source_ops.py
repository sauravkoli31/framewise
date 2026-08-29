"""source_ops — the source-scoped operation state engine (§P1.1).

A DB-backed compare-and-swap finite state machine. `Source.status` is the flat
state; this module is the single writer of that column and the single
serialization point for every source-scoped mutation (rebuild, scan, delete,
auto-scan-on-create). Two layers:

- a *pure* transition table (`next_state`) — the only place legal moves live;
- a guarded-UPDATE executor (`try_transition` and friends, added in Task 3) that
  applies a transition atomically under concurrent workers on legacy database AND Postgres.

Handlers call `next_state`/`try_transition`; nothing else touches `sources.status`.
"""
from datetime import datetime, timedelta, timezone
from enum import Enum

from sqlalchemy import text
from sqlalchemy.orm import Session


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SourceState(str, Enum):
    """The flat source status — the value IS the string stored in `sources.status`.

    The op-state machine has two NON-BUSY (claimable) states and the rest busy:
      * ``IDLE`` — healthy, no op in flight.
      * ``UNAVAILABLE`` — TERMINAL "offline mount" parking state written by
        ``scan_source`` when the root is unreadable / a populated source yields 0
        files (see ``media.handlers`` reconciliation note). It is NOT busy: a rescan
        can re-claim it to recover (re-run discovery; recover to IDLE when the mount
        returns) and a DELETE can proceed from it. ``NON_BUSY_STATES`` enumerates
        both so the claim/CAS paths treat them uniformly.
    Every other state means "busy — serialize."
    """
    IDLE = "idle"
    UNAVAILABLE = "unavailable"
    SCANNING = "scanning"
    DELETING = "deleting"
    REBUILD_PURGING = "rebuild_purging"
    REBUILD_RESCANNING = "rebuild_rescanning"


# The non-busy (claimable) states. A SCAN or DELETE may be claimed from EITHER of
# these; everything else is a busy op that must serialize. ``claim`` walks these in
# order so an UNAVAILABLE source recovers via a rescan and can be deleted.
NON_BUSY_STATES: tuple["SourceState", ...] = (
    SourceState.IDLE, SourceState.UNAVAILABLE)


class SourceEvent(str, Enum):
    """Events that drive transitions. Initial claims (REBUILD/SCAN/DELETE) leave
    IDLE; the rebuild orchestration steps and RELEASE move within/out of a busy
    state."""
    REBUILD = "rebuild"
    SCAN = "scan"
    DELETE = "delete"
    PURGE_PROGRESS = "purge_progress"
    PURGE_DONE = "purge_done"
    VIDEOS_READY = "videos_ready"
    RELEASE = "release"


# The §P1.1 transition table, as a dict-of-dicts. Absent (state, event) => illegal.
# Note: DELETING+RELEASE returns IDLE; the caller then deletes the row (the engine
# only ever leaves a row in a valid state — removal is the caller's concern).
_TRANSITIONS: dict[SourceState, dict[SourceEvent, SourceState]] = {
    SourceState.IDLE: {
        SourceEvent.REBUILD: SourceState.REBUILD_PURGING,
        SourceEvent.SCAN: SourceState.SCANNING,
        SourceEvent.DELETE: SourceState.DELETING,
    },
    # An UNAVAILABLE (offline-mount) source is re-claimable: a rescan recovers it
    # (re-run discovery; back to IDLE when the mount returns) and a delete may
    # proceed from it. REBUILD is allowed too (it claims REBUILD_PURGING) so a
    # wedged-unavailable source isn't permanently un-rebuildable. (C3)
    SourceState.UNAVAILABLE: {
        SourceEvent.REBUILD: SourceState.REBUILD_PURGING,
        SourceEvent.SCAN: SourceState.SCANNING,
        SourceEvent.DELETE: SourceState.DELETING,
    },
    SourceState.REBUILD_PURGING: {
        SourceEvent.PURGE_PROGRESS: SourceState.REBUILD_PURGING,
        SourceEvent.PURGE_DONE: SourceState.REBUILD_RESCANNING,
    },
    SourceState.REBUILD_RESCANNING: {
        SourceEvent.VIDEOS_READY: SourceState.IDLE,
    },
    SourceState.SCANNING: {
        SourceEvent.RELEASE: SourceState.IDLE,
    },
    SourceState.DELETING: {
        SourceEvent.RELEASE: SourceState.IDLE,
    },
}


def next_state(state: SourceState, event: SourceEvent) -> SourceState | None:
    """Pure: return the target state for (state, event), or None if illegal.

    This is the only definition of which transitions are legal; the CAS executor
    consults it before issuing a guarded UPDATE."""
    return _TRANSITIONS.get(state, {}).get(event)


# --- CAS executor (Task 3) ---------------------------------------------------

def try_transition(session: Session, source_id: int, expected: SourceState,
                   target: SourceState, *, worker_id: str | None = None,
                   job_id: int | None = None, lease_seconds: int | None = None,
                   now: datetime | None = None) -> bool:
    """Atomically move a source from `expected` to `target` via ONE guarded
    UPDATE; return True iff this caller won (a row changed).

    The guard `status=:expected AND (op_worker_id IS NULL OR op_worker_id=:me)`
    is the compare-and-swap: it is correct under concurrent callers on Postgres
    (the atomic UPDATE serializes at the row) AND on legacy database (the single writer
    serializes the two UPDATEs; the loser's WHERE then matches zero rows). The
    own-or-unowned clause lets the owning worker re-assert/renew its lease while
    refusing a different worker.

    Does NOT commit — the caller controls the transaction. The guard's
    cross-process correctness relies on the caller committing promptly (an
    uncommitted winner holds the write lock; a concurrent claimer blocks until
    commit/rollback, then re-evaluates the guard against the committed state).

    LEASE-FORMAT INVARIANT: op_lease_until MUST be written as
    `_utcnow().isoformat()` — a UTC-aware datetime formatted as
    "YYYY-MM-DDTHH:MM:SS+00:00". This is the only format reclaim_stale_ops
    compares against (also via isoformat()), so lexical string ordering equals
    chronological ordering on legacy database. A non-UTC-offset write (e.g. naive
    datetime, local tz, or a raw ORM column write) would silently mis-sort the
    "<" comparison and either over-reclaim or fail to reclaim stale ops.
    """
    now = now or _utcnow()
    # Lease stored as isoformat() — see LEASE-FORMAT INVARIANT above.
    lease_until = (now + timedelta(seconds=lease_seconds)).isoformat() \
        if lease_seconds is not None else None
    row = session.execute(text("""
        UPDATE sources
        SET status=:target, op_worker_id=:wid, op_lease_until=:lease, op_job_id=:job
        WHERE id=:id AND status=:expected
          AND (op_worker_id IS NULL OR op_worker_id=:wid)
        RETURNING id
    """), {
        "target": target.value, "wid": worker_id, "lease": lease_until,
        "job": job_id, "id": source_id, "expected": expected.value,
    }).fetchone()
    return row is not None


def claim(session: Session, source_id: int, event: SourceEvent, *,
          worker_id: str, job_id: int | None, lease_seconds: int) -> bool:
    """Initial claim of a NON-BUSY source for `event` (REBUILD/SCAN/DELETE).

    A source is claimable from either non-busy state — ``IDLE`` (healthy) or
    ``UNAVAILABLE`` (offline-mount parking). We try each in ``NON_BUSY_STATES``
    order via the guarded CAS: the first whose transition is legal AND whose
    expected status matches the row wins (recovery from UNAVAILABLE, C3). Returns
    False if the event has no legal transition from any non-busy state, or the
    source is busy / lost the race. Does NOT commit.

    Each attempt is one atomic guarded UPDATE keyed on `status=:expected`, so at
    most one attempt can match (the row is in exactly one state) — there is no
    double-claim risk from trying both."""
    for expected in NON_BUSY_STATES:
        target = next_state(expected, event)
        if target is None:
            continue
        if try_transition(session, source_id, expected, target,
                          worker_id=worker_id, job_id=job_id,
                          lease_seconds=lease_seconds):
            return True
    return False


def release_to_idle(session: Session, source_id: int, *, worker_id: str) -> bool:
    """Release an op back to IDLE and null the op fields — but only if `worker_id`
    owns it. Returns True iff a row changed. Does NOT commit."""
    row = session.execute(text("""
        UPDATE sources
        SET status='idle', op_worker_id=NULL, op_lease_until=NULL, op_job_id=NULL
        WHERE id=:id AND op_worker_id=:wid
        RETURNING id
    """), {"id": source_id, "wid": worker_id}).fetchone()
    return row is not None


def current_op(session: Session, source_id: int) -> tuple[SourceState, int | None]:
    """Read (status, op_job_id) for a source. Raises if the source is unknown."""
    row = session.execute(
        text("SELECT status, op_job_id FROM sources WHERE id=:id"),
        {"id": source_id}).fetchone()
    if row is None:
        raise ValueError(f"unknown source {source_id}")
    return SourceState(row.status), row.op_job_id


# --- Stale-op reclaim + force-clear (Task 4) --------------------------------

# A source's op is "dead" when its lease has passed (or was never set) AND its
# op_job_id is not pointing at a live (queued/running) job — mirrors the orphan
# predicate in queue.reclaim_orphans (a live job's lease is set well above the
# longest op, so a working op is never expired-reclaimed).
_STALE_PREDICATE = """
    status <> 'idle'
    AND (op_lease_until IS NULL OR op_lease_until < :now)
    AND NOT EXISTS (
        SELECT 1 FROM jobs
        WHERE jobs.id = sources.op_job_id
          AND jobs.status IN ('queued', 'running')
    )
"""


def reclaim_stale_ops(session: Session, *, now: datetime | None = None) -> int:
    """Reset stuck source ops so a crashed/abandoned op can resume or be retried.

    For each non-idle source whose lease expired AND whose op_job_id is not a live
    job:
    - SCANNING / DELETING  -> IDLE, op fields cleared (nothing to resume — the
      orchestrator/route re-claims fresh).
    - REBUILD_PURGING / REBUILD_RESCANNING -> keep the state (it is the resume
      point) but null op_worker_id/op_lease_until so the orchestrator can re-claim
      via the own-or-unowned CAS and continue (re-enqueue is handled by the
      orchestrator in Task 9).

    Returns the number of sources reset. Does NOT commit (caller controls txn);
    mirror the periodic `queue.reclaim_orphans` sweep cadence at the call site.

    LEASE-FORMAT INVARIANT: the `:now` parameter is compared lexically against
    op_lease_until via `op_lease_until < :now`. Both sides MUST use the same
    isoformat() representation (UTC "+00:00" offset) so lexical order equals
    chronological order on legacy database. See try_transition for the write-side invariant.
    """
    now_iso = (now or _utcnow()).isoformat()

    # Reset scan/delete ops fully to idle.
    reset = session.execute(text(f"""
        UPDATE sources
        SET status='idle', op_worker_id=NULL, op_lease_until=NULL, op_job_id=NULL
        WHERE {_STALE_PREDICATE}
          AND status IN ('scanning', 'deleting')
    """), {"now": now_iso})

    # Unfence rebuild ops: keep the state (resume point), drop owner + lease so the
    # orchestrator can re-claim. op_job_id is left for progress/coalesce reference.
    unfence = session.execute(text(f"""
        UPDATE sources
        SET op_worker_id=NULL, op_lease_until=NULL
        WHERE {_STALE_PREDICATE}
          AND status IN ('rebuild_purging', 'rebuild_rescanning')
    """), {"now": now_iso})

    return reset.rowcount + unfence.rowcount


def force_clear(session: Session, source_id: int) -> None:
    """Operator escape hatch: unconditionally reset a source to IDLE and null its
    op fields, regardless of lease or live job (analogous to queue.retry_failed).
    Use to break a wedged source. Does NOT commit."""
    session.execute(text("""
        UPDATE sources
        SET status='idle', op_worker_id=NULL, op_lease_until=NULL, op_job_id=NULL
        WHERE id=:id
    """), {"id": source_id})
