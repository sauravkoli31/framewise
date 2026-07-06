import json
import logging
import os
from datetime import datetime, timedelta, timezone
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from framewise.contracts.enums import JobType
from framewise.contracts.payloads import validate_payload
from framewise.db.models import Job

log = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(session: Session, job_type: JobType, payload: dict,
            priority: int = 100) -> Job:
    validate_payload(job_type, payload)  # fail fast on bad payload
    job = Job(type=job_type.value, payload=json.dumps(payload), priority=priority)
    session.add(job)
    session.flush()
    return job


def enqueue_coalesced(session: Session, job_type: JobType, payload: dict,
                      priority: int = 100, *,
                      scope_source_id: int | None = None) -> "Job | None":
    """Enqueue only if no MATCHING job of this type is already QUEUED.

    Coalescing collapses bursty re-enqueues into a single pending job. Two scopes:

    - **Global** (``scope_source_id=None``, the default): collapse against ANY queued
      job of this type — correct for genuinely library-wide types (e.g. RECLUSTER:
      one pending recluster subsumes every per-video request).

    - **Source-scoped** (``scope_source_id=<id>``): collapse ONLY against a queued
      job of this type whose payload ``source_id`` equals ``scope_source_id`` (I4).
      Per-source job types (SCAN_SOURCE, REBUILD_SOURCE) MUST use this — otherwise a
      queued scan for source A would wrongly drop a scan request for source B, and
      concurrent REBUILD_SOURCE continuations for different sources would stall.

    A job already RUNNING does not block a new enqueue — the new one picks up work
    added after that run started. Returns the new Job, or None if coalesced away."""
    if scope_source_id is None:
        exists = session.execute(
            text("SELECT 1 FROM jobs WHERE type=:t AND status='queued' LIMIT 1"),
            {"t": job_type.value}).first()
    else:
        # Match the queued job's payload source_id (dialect-aware JSON extraction).
        # sid is an int (route/handler arg) so it is safe to bind as a parameter.
        dialect = session.bind.dialect.name
        if dialect == "postgresql":
            sid_expr = "CAST(payload::jsonb ->> 'source_id' AS INTEGER)"
        else:  # sqlite (and the test backend)
            sid_expr = "json_extract(payload, '$.source_id')"
        exists = session.execute(
            text(f"SELECT 1 FROM jobs WHERE type=:t AND status='queued' "
                 f"AND {sid_expr} = :sid LIMIT 1"),
            {"t": job_type.value, "sid": scope_source_id}).first()
    if exists:
        return None
    return enqueue(session, job_type, payload, priority)


def enqueue_unless_pending(session: Session, job_type: JobType, payload: dict,
                           priority: int = 100, *,
                           video_id_key: str = "video_id") -> "Job | None":
    """Enqueue only if no job of this type for the same video is already QUEUED
    or RUNNING.

    Per-video pipeline steps (PROBE, HASH_VIDEO) must not double-run: a second
    rescan that arrives before the first scan's PROBE drains would otherwise
    enqueue a duplicate and every downstream job (THUMBNAIL → SAMPLE_FRAMES →
    DETECT_FACES) would run twice. Unlike ``enqueue_coalesced``, a RUNNING job
    also blocks — the running job is doing exactly this video's work, so a new
    enqueue adds nothing. ``video_id_key`` is a code-level constant (never user
    input), so interpolating it into the JSON-extraction expression is safe.
    Returns the new Job, or None if suppressed."""
    vid = payload[video_id_key]
    dialect = session.bind.dialect.name
    if dialect == "postgresql":
        vid_expr = f"CAST(payload::jsonb ->> '{video_id_key}' AS INTEGER)"
    else:  # sqlite (and the test backend)
        vid_expr = f"json_extract(payload, '$.{video_id_key}')"
    exists = session.execute(
        text(f"SELECT 1 FROM jobs WHERE type=:t AND status IN ('queued','running') "
             f"AND {vid_expr} = :vid LIMIT 1"),
        {"t": job_type.value, "vid": vid}).first()
    if exists:
        return None
    return enqueue(session, job_type, payload, priority)


def claim_next(conn: Connection, worker_id: str, lease_seconds: int,
               exclude_types: set | None = None) -> dict | None:
    lease_until = (_utcnow() + timedelta(seconds=lease_seconds)).isoformat()
    params = {"wid": worker_id, "lease": lease_until, "now": _utcnow().isoformat()}
    exclude_sql = ""
    if exclude_types:
        names = [t.value for t in exclude_types]
        placeholders = ",".join(f":ex{i}" for i in range(len(names)))
        exclude_sql = f" AND type NOT IN ({placeholders})"
        params.update({f"ex{i}": n for i, n in enumerate(names)})
    locking = " FOR UPDATE SKIP LOCKED" if conn.dialect.name == "postgresql" else ""
    row = conn.execute(text(f"""
        UPDATE jobs
        SET status='running', worker_id=:wid, lease_until=:lease,
            lease_epoch=lease_epoch+1, attempts=attempts+1, started_at=:now
        WHERE id = (SELECT id FROM jobs
                    WHERE status='queued' AND attempts < max_attempts{exclude_sql}
                    ORDER BY priority, id LIMIT 1{locking})
        RETURNING id, type, payload, attempts, lease_epoch
    """), params).fetchone()
    conn.commit()
    if row is None:
        return None
    return {"id": row.id, "type": row.type, "payload": json.loads(row.payload),
            "attempts": row.attempts, "lease_epoch": row.lease_epoch}


# Terminal writes (release/complete/fail) are fenced on the lease_epoch minted
# by claim_next: a reclaimed job's stale worker holds an older epoch, so its
# terminal UPDATE matches 0 rows instead of clobbering the live claim's state
# (reachable in multi-worker Postgres mode). Epoch/worker_id are optional so
# direct callers (tests, admin paths) that never claimed keep unfenced behavior.

def _fence(job_id: int, lease_epoch: int | None,
           worker_id: str | None) -> tuple[str, dict]:
    sql, params = "", {"i": job_id}
    if lease_epoch is not None:
        sql += " AND lease_epoch=:ep"
        params["ep"] = lease_epoch
    if worker_id is not None:
        sql += " AND worker_id=:fwid"
        params["fwid"] = worker_id
    return sql, params


def _warn_if_stale(res, op: str, job_id: int, lease_epoch: int | None,
                   worker_id: str | None) -> None:
    if (lease_epoch is not None or worker_id is not None) and res.rowcount == 0:
        log.warning("stale lease write ignored: %s job=%s epoch=%s worker=%s",
                    op, job_id, lease_epoch, worker_id)


def release(conn: Connection, job_id: int, lease_epoch: int | None = None,
            worker_id: str | None = None) -> None:
    """Return a claimed job to the queue and undo the claim-time attempts bump,
    so an infra outage (RemoteUnavailable) costs zero retry budget."""
    fence_sql, params = _fence(job_id, lease_epoch, worker_id)
    res = conn.execute(text(f"""
        UPDATE jobs SET status='queued', attempts=attempts-1,
            worker_id=NULL, lease_until=NULL WHERE id=:i{fence_sql}
    """), params)
    conn.commit()
    _warn_if_stale(res, "release", job_id, lease_epoch, worker_id)


def complete(conn: Connection, job_id: int, lease_epoch: int | None = None,
             worker_id: str | None = None) -> None:
    fence_sql, params = _fence(job_id, lease_epoch, worker_id)
    res = conn.execute(
        text(f"UPDATE jobs SET status='done', finished_at=:n WHERE id=:i{fence_sql}"),
        {"n": _utcnow().isoformat(), **params})
    conn.commit()
    _warn_if_stale(res, "complete", job_id, lease_epoch, worker_id)


def fail(conn: Connection, job_id: int, error: str,
         lease_epoch: int | None = None, worker_id: str | None = None) -> None:
    # stamp finished_at only when the job becomes terminally failed (a requeue
    # keeps it NULL) so the activity "recent" list orders failures by when they
    # actually finished — NULL sorts last in a DESC ordering.
    # Inside a CASE the bound ISO-string param types as `text`; Postgres won't
    # assign text->timestamp there (direct assignment elsewhere coerces fine), so
    # cast it for PG. SQLite has no `timestamp` cast type — leave its param bare.
    ts = "CAST(:n AS TIMESTAMP)" if conn.dialect.name == "postgresql" else ":n"
    fence_sql, params = _fence(job_id, lease_epoch, worker_id)
    res = conn.execute(text(f"""
        UPDATE jobs
        SET status=CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'queued' END,
            finished_at=CASE WHEN attempts >= max_attempts THEN {ts} ELSE NULL END,
            error=:e, worker_id=NULL, lease_until=NULL
        WHERE id=:i{fence_sql}
    """), {"e": error, "n": _utcnow().isoformat(), **params})
    conn.commit()
    _warn_if_stale(res, "fail", job_id, lease_epoch, worker_id)


def retry_failed(conn: Connection) -> int:
    """Reset terminally-'failed' jobs back to 'queued' with a fresh attempts
    budget so the worker picks them up again (e.g. after fixing the cause of the
    failure). Returns how many jobs were requeued."""
    res = conn.execute(text("""
        UPDATE jobs SET status='queued', attempts=0, worker_id=NULL,
            lease_until=NULL, error=NULL, started_at=NULL, finished_at=NULL
        WHERE status='failed'
    """))
    conn.commit()
    return res.rowcount


def reclaim_orphans(conn: Connection, worker_id: str | None = None) -> int:
    """Re-queue 'running' jobs that are no longer being worked:
    - those whose lease has expired (a dead / stalled worker), and
    - when `worker_id` is given (call this at a worker's own startup) any job
      still marked running under THAT worker's id — a fresh start means the
      previous process holding them is gone, so reclaim them regardless of lease.

    The lease is set well above the longest job, so a LIVE job is never
    expired-reclaimed; the periodic call (worker_id=None) only frees genuine
    orphans. Long handlers (e.g. a big source scan over a slow network share)
    extend their lease via `renew_lease` on a separate connection, so they keep
    their claim across a walk that outlasts the base lease.
    """
    # Build the own-worker clause only when a worker_id is given. Passing a NULL
    # :wid (the periodic call) and testing `:wid IS NOT NULL` makes Postgres'
    # typed-parameter protocol fail with AmbiguousParameter — so omit it instead.
    own = " OR worker_id = :wid" if worker_id else ""
    params: dict = {"now": _utcnow().isoformat()}
    if worker_id:
        params["wid"] = worker_id
    res = conn.execute(text(f"""
        UPDATE jobs SET status='queued', worker_id=NULL, lease_until=NULL
        WHERE status='running'
          AND ((lease_until IS NULL OR lease_until < :now){own})
    """), params)
    conn.commit()
    return res.rowcount


def renew_lease(conn: Connection, job_id: int | None, lease_seconds: int | None = None) -> None:
    """Extend a running job's lease (heartbeat) so a long handler isn't reclaimed
    as an orphan. Self-commits on a fresh connection from the same engine so the
    new lease_until is visible to reclaim_orphans immediately. No-op if job_id is None."""
    if job_id is None:
        return
    if lease_seconds is None:
        lease_seconds = int(os.environ.get("FRAMEWISE_JOB_LEASE_SECONDS", "1200"))
    lease_until = (_utcnow() + timedelta(seconds=lease_seconds)).isoformat()
    with conn.engine.connect() as c:
        c.execute(text("UPDATE jobs SET lease_until=:l WHERE id=:i AND status='running'"),
                  {"l": lease_until, "i": job_id})
        c.commit()
