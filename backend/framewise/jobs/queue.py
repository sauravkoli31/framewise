import json
from datetime import datetime, timedelta, timezone
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from framewise.contracts.enums import JobType
from framewise.contracts.payloads import validate_payload
from framewise.db.models import Job


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(session: Session, job_type: JobType, payload: dict,
            priority: int = 100) -> Job:
    validate_payload(job_type, payload)  # fail fast on bad payload
    job = Job(type=job_type.value, payload=json.dumps(payload), priority=priority)
    session.add(job)
    session.flush()
    return job


def claim_next(conn: Connection, worker_id: str, lease_seconds: int) -> dict | None:
    lease_until = (_utcnow() + timedelta(seconds=lease_seconds)).isoformat()
    row = conn.execute(text("""
        UPDATE jobs
        SET status='running', worker_id=:wid, lease_until=:lease,
            lease_epoch=lease_epoch+1, attempts=attempts+1, started_at=:now
        WHERE id = (SELECT id FROM jobs
                    WHERE status='queued' AND attempts < max_attempts
                    ORDER BY priority, id LIMIT 1)
        RETURNING id, type, payload, attempts, lease_epoch
    """), {"wid": worker_id, "lease": lease_until, "now": _utcnow().isoformat()}).fetchone()
    conn.commit()
    if row is None:
        return None
    return {"id": row.id, "type": row.type, "payload": json.loads(row.payload),
            "attempts": row.attempts, "lease_epoch": row.lease_epoch}


def complete(conn: Connection, job_id: int) -> None:
    conn.execute(text("UPDATE jobs SET status='done', finished_at=:n WHERE id=:i"),
                 {"n": _utcnow().isoformat(), "i": job_id})
    conn.commit()


def fail(conn: Connection, job_id: int, error: str) -> None:
    # stamp finished_at only when the job becomes terminally failed (a requeue
    # keeps it NULL) so the activity "recent" list orders failures by when they
    # actually finished — NULL sorts last in a DESC ordering.
    conn.execute(text("""
        UPDATE jobs
        SET status=CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'queued' END,
            finished_at=CASE WHEN attempts >= max_attempts THEN :n ELSE NULL END,
            error=:e, worker_id=NULL, lease_until=NULL
        WHERE id=:i
    """), {"e": error, "n": _utcnow().isoformat(), "i": job_id})
    conn.commit()


def reclaim_orphans(conn: Connection) -> int:
    res = conn.execute(text("""
        UPDATE jobs SET status='queued', worker_id=NULL, lease_until=NULL
        WHERE status='running' AND (lease_until IS NULL OR lease_until < :now)
    """), {"now": _utcnow().isoformat()})
    conn.commit()
    return res.rowcount
