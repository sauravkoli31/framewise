import os
import time
from datetime import datetime, timezone

from sqlalchemy.engine import Connection
from framewise.contracts.enums import JobType
from framewise.jobs import queue as q
from framewise.jobs.logs import log_event
from framewise.worker.registry import HANDLERS

# A job's lease must comfortably exceed the longest single job so a LIVE job is
# never reclaimed as an orphan. Jobs are bounded (frame steps cap at ~600 frames
# regardless of video length), so minutes; default 20m, override via env.
DEFAULT_LEASE_SECONDS = int(os.environ.get("FRAMEWISE_JOB_LEASE_SECONDS", "1200"))


def run_once(conn: Connection, worker_id: str,
             lease_seconds: int = DEFAULT_LEASE_SECONDS) -> bool:
    job = q.claim_next(conn, worker_id=worker_id, lease_seconds=lease_seconds)
    if job is None:
        return False
    vid = job["payload"].get("video_id") if isinstance(job["payload"], dict) else None
    log_event(conn, job["type"], "started", job_id=job["id"], video_id=vid)
    t0 = datetime.now(timezone.utc)
    handler = HANDLERS.get(JobType(job["type"]))
    try:
        if handler is None:
            raise RuntimeError(f"no handler for {job['type']}")
        handler(job["payload"], {"conn": conn, "job_id": job["id"], "video_id": vid})
        q.complete(conn, job["id"])
        dt = (datetime.now(timezone.utc) - t0).total_seconds()
        log_event(conn, job["type"], f"done in {dt:.1f}s", job_id=job["id"], video_id=vid)
    except Exception as exc:  # noqa: BLE001
        q.fail(conn, job["id"], str(exc))
        log_event(conn, job["type"], str(exc), level="error", job_id=job["id"], video_id=vid)
    return True


def run_forever(engine, worker_id: str, idle_sleep: float = 0.5,
                reclaim_interval: float = 60.0) -> None:
    # On startup, reclaim genuine orphans AND any job still 'running' under this
    # worker's own id (a previous instance that was killed mid-job).
    with engine.connect() as conn:
        q.reclaim_orphans(conn, worker_id=worker_id)
    last_reclaim = time.monotonic()
    while True:
        # Periodically free expired-lease orphans (e.g. a crashed worker that
        # never restarts). Expired-only, so a live long job is never touched.
        if time.monotonic() - last_reclaim >= reclaim_interval:
            with engine.connect() as conn:
                q.reclaim_orphans(conn)
            last_reclaim = time.monotonic()
        with engine.connect() as conn:
            if not run_once(conn, worker_id=worker_id):
                time.sleep(idle_sleep)
