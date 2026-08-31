import time
from datetime import datetime, timezone

from sqlalchemy.engine import Connection
from framewise.config import get_settings
from framewise.contracts.enums import JobType
from framewise.faces.inference import RemoteUnavailable
from framewise.jobs import queue as q
from framewise.jobs.logs import log_event
from framewise.jobs.registry import HANDLERS


def run_once(conn: Connection, worker_id: str,
             lease_seconds: int | None = None,
             exclude_types: set[JobType] | None = None, health=None,
             include_types: set[JobType] | None = None) -> bool:
    # None -> settings.job_lease_seconds. A job's lease must comfortably
    # exceed the longest single job so a LIVE job is never reclaimed as an
    # orphan. Jobs are bounded (frame steps cap at ~600 frames regardless of
    # video length), so minutes; default 20m, override via env (single
    # source shared with jobs.queue.renew_lease — see Settings.job_lease_seconds).
    if lease_seconds is None:
        lease_seconds = get_settings().job_lease_seconds
    job = q.claim_next(conn, worker_id=worker_id, lease_seconds=lease_seconds,
                       exclude_types=exclude_types, include_types=include_types)
    if job is None:
        return False
    vid = job["payload"].get("video_id") if isinstance(job["payload"], dict) else None
    # Fence every terminal write on the claim's lease_epoch + this worker's id:
    # if the job was reclaimed and re-claimed while we ran, our write must not
    # clobber the live claim's state (queue._warn_if_stale logs the drop).
    epoch = job["lease_epoch"]
    log_event(conn, job["type"], "started", job_id=job["id"], video_id=vid)
    t0 = datetime.now(timezone.utc)
    handler = HANDLERS.get(JobType(job["type"]))
    try:
        if handler is None:
            raise RuntimeError(f"no handler for {job['type']}")
        handler(job["payload"], {"conn": conn, "job_id": job["id"], "video_id": vid,
                                 "worker_id": worker_id})
        q.complete(conn, job["id"], lease_epoch=epoch, worker_id=worker_id)
        dt = (datetime.now(timezone.utc) - t0).total_seconds()
        log_event(conn, job["type"], f"done in {dt:.1f}s", job_id=job["id"], video_id=vid)
    except RemoteUnavailable as exc:
        # Infra outage: hand the job back unpenalized and mark the remote down so
        # the next ticks skip DETECT_FACES until it recovers.
        q.release(conn, job["id"], lease_epoch=epoch, worker_id=worker_id)
        if health is not None:
            health.healthy, health.last_error = False, str(exc)
        log_event(conn, job["type"], f"remote unavailable, released: {exc}",
                  level="warning", job_id=job["id"], video_id=vid)
    except Exception as exc:  # noqa: BLE001
        q.fail(conn, job["id"], str(exc), lease_epoch=epoch, worker_id=worker_id)
        log_event(conn, job["type"], str(exc), level="error", job_id=job["id"], video_id=vid)
    return True


def worker_tick(engine, worker_id: str, health,
                lease_seconds: int | None = None,
                include_types: set[JobType] | None = None,
                exclude_types: set[JobType] | None = None) -> bool:
    """One worker iteration: resolve ML config, refresh remote health on its TTL,
    exclude DETECT_FACES while a remote is down, then claim+run one job."""
    import time

    from sqlalchemy.orm import Session

    from framewise.faces.backends import resolve_ml_config
    from framewise.worker.health import exclude_for, refresh_if_due

    with engine.connect() as conn:
        cfg = resolve_ml_config(Session(bind=conn))
    if cfg.mode == "remote":
        refresh_if_due(cfg, health, now=time.monotonic())
    dynamic_exclude = exclude_for(cfg, health)
    effective_exclude = set(exclude_types or ()) | dynamic_exclude
    with engine.connect() as conn:
        return run_once(conn, worker_id=worker_id, lease_seconds=lease_seconds,
                        exclude_types=effective_exclude or None, health=health,
                        include_types=include_types)


def run_forever(engine, worker_id: str, idle_sleep: float = 0.5,
                reclaim_interval: float = 60.0,
                reap_interval: float = 3600.0,
                gc_interval: float = 3600.0,
                include_types: set[JobType] | None = None,
                exclude_types: set[JobType] | None = None) -> None:
    from sqlalchemy.orm import Session

    from framewise.config import get_settings
    from framewise.faces.reference_reaper import (
        reap_old_searches,
        reap_unattached_references,
    )
    from framewise.sources import source_ops
    from framewise.sources.artifact_gc import sweep_orphan_artifacts
    from framewise.worker.health import RemoteHealth

    # On startup, reclaim genuine orphans AND any job still 'running' under this
    # worker's own id (a previous instance that was killed mid-job).
    with engine.connect() as conn:
        q.reclaim_orphans(conn, worker_id=worker_id)
    health = RemoteHealth()
    now = time.monotonic()
    last_reclaim = now
    last_reap = now
    last_gc = now
    while True:
        # Periodically free expired-lease orphans (e.g. a crashed worker that
        # never restarts). Expired-only, so a live long job is never touched.
        # Reclaim stuck SOURCE ops on the same cadence (C2): a crashed scan/delete/
        # rebuild whose lease expired is reset/unfenced so the source isn't wedged
        # forever (mirrors the job-orphan sweep). Best-effort — never crash the loop.
        if time.monotonic() - last_reclaim >= reclaim_interval:
            with engine.connect() as conn:
                q.reclaim_orphans(conn)
            try:
                with engine.connect() as conn, Session(bind=conn) as s:
                    source_ops.reclaim_stale_ops(s)
                    s.commit()
            except Exception:  # noqa: BLE001 - reclaim must not stop the worker
                pass
            last_reclaim = time.monotonic()
        # Periodically prune abandoned (unconfirmed) reference uploads + their
        # artifacts. Short-lived session; best-effort (never crash the loop).
        if time.monotonic() - last_reap >= reap_interval:
            try:
                with engine.connect() as conn, Session(bind=conn) as s:
                    reap_unattached_references(s)
                    reap_old_searches(s)
                    s.commit()
            except Exception:  # noqa: BLE001 - reaping must not stop the worker
                pass
            last_reap = time.monotonic()
        # Periodically reclaim orphaned artifact FILES on disk (C1) — the disk-side
        # complement to the set-based row purge. One bounded kind per call (round-
        # robin), guarded so it can never kill the loop. Hourly per its docstring.
        if time.monotonic() - last_gc >= gc_interval:
            try:
                with engine.connect() as conn, Session(bind=conn) as s:
                    sweep_orphan_artifacts(s, get_settings().data_dir)
                    s.commit()
            except Exception:  # noqa: BLE001 - GC must not stop the worker
                pass
            last_gc = time.monotonic()
        if not worker_tick(engine, worker_id, health,
                           include_types=include_types,
                           exclude_types=exclude_types):
            time.sleep(idle_sleep)
