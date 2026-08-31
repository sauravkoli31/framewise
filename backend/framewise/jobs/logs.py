"""Worker-written processing telemetry (JobLog) + the activity snapshot the
monitor reads. The worker is the single DB writer, so log_event commits a row
on its Connection at job-lifecycle boundaries."""
import json
from datetime import datetime, timezone

from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from framewise.db.models import Job, JobLog, Video


def log_event(conn: Connection, kind: str, message: str, *, level: str = "info",
              job_id: int | None = None, video_id: int | None = None) -> None:
    """Append a JobLog row and commit (best-effort; never raise into the worker)."""
    try:
        conn.execute(text(
            "INSERT INTO job_logs (job_id, video_id, kind, level, message, created_at) "
            "VALUES (:j, :v, :k, :l, :m, :t)"),
            {"j": job_id, "v": video_id, "k": kind, "l": level, "m": message,
             "t": datetime.now(timezone.utc).isoformat()})
        conn.commit()
    except Exception:  # noqa: BLE001 - telemetry must not break a job
        pass


_RUNNING_JOB_COLS = (Job.id, Job.type, Job.payload, Job.status, Job.attempts,
                     Job.error, Job.created_at, Job.started_at, Job.finished_at)


def _iso_utc(value: datetime | None) -> str | None:
    """Serialize PostgreSQL's timezone-naive UTC values unambiguously."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.isoformat()


def _job_dict(row, filenames: dict[int, str]) -> dict:
    try:
        payload = json.loads(row.payload or "{}")
    except (ValueError, TypeError):
        payload = {}
    vid = payload.get("video_id")
    return {"id": row.id, "type": row.type, "status": row.status,
            "attempts": row.attempts, "error": row.error,
            "video_id": vid, "filename": filenames.get(vid),
            "created_at": _iso_utc(row.created_at),
            "started_at": _iso_utc(row.started_at),
            "finished_at": _iso_utc(row.finished_at)}


def _resolve_filenames(session: Session, jobs) -> dict[int, str]:
    ids = set()
    for j in jobs:
        try:
            vid = json.loads(j.payload or "{}").get("video_id")
        except (ValueError, TypeError):
            vid = None
        if vid is not None:
            ids.add(vid)
    if not ids:
        return {}
    return {i: fn for i, fn in session.execute(
        select(Video.id, Video.filename).where(Video.id.in_(ids))).all()}


def build_activity_snapshot(session: Session, after_log_id: int = 0,
                            recent_limit: int = 40, log_limit: int = 200) -> dict:
    """Assemble the monitor payload: totals, running jobs, recent finished/failed
    jobs, and JobLog lines with id > after_log_id (the stream cursor)."""
    # Job-log identifiers use PostgreSQL INTEGER.
    after_log_id = max(0, min(after_log_id, 2**31 - 1))
    totals = {"queued": 0, "running": 0, "done": 0, "failed": 0}
    for status, n in session.execute(
            select(Job.status, func.count()).group_by(Job.status)).all():
        if status in totals:
            totals[status] = n

    running = session.execute(
        select(*_RUNNING_JOB_COLS).where(Job.status == "running")
        .order_by(Job.started_at.desc())).all()
    recent = session.execute(
        select(*_RUNNING_JOB_COLS).where(Job.status.in_(("done", "failed")))
        .order_by(Job.finished_at.desc(), Job.id.desc()).limit(recent_limit)).all()
    fns = _resolve_filenames(session, list(running) + list(recent))

    logs = session.execute(
        select(JobLog).where(JobLog.id > after_log_id)
        .order_by(JobLog.id).limit(log_limit)).scalars().all()
    last_id = logs[-1].id if logs else after_log_id

    return {
        "totals": totals,
        "running": [_job_dict(r, fns) for r in running],
        "recent": [_job_dict(r, fns) for r in recent],
        "logs": [{"id": g.id, "job_id": g.job_id, "video_id": g.video_id,
                  "kind": g.kind, "level": g.level, "message": g.message,
                  "created_at": _iso_utc(g.created_at)}
                 for g in logs],
        "last_log_id": last_id,
    }
