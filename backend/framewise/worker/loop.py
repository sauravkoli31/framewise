import time
from datetime import datetime, timezone

from sqlalchemy.engine import Connection
from framewise.contracts.enums import JobType
from framewise.jobs import queue as q
from framewise.jobs.logs import log_event
from framewise.worker.registry import HANDLERS


def run_once(conn: Connection, worker_id: str, lease_seconds: int = 75) -> bool:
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


def run_forever(engine, worker_id: str, idle_sleep: float = 0.5) -> None:
    with engine.connect() as conn:
        q.reclaim_orphans(conn)  # reclaim on start
    while True:
        with engine.connect() as conn:
            if not run_once(conn, worker_id=worker_id):
                time.sleep(idle_sleep)
