# Remote ML — Phase D: Failure Handling Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When a configured remote ML service is down, pause GPU work instead of burning retries: a health watch flips remote health, the worker excludes `DETECT_FACES` while unhealthy, and a `RemoteUnavailable` from a job releases it no-penalty and leaves the video resumable.

**Architecture:** `queue.claim_next` gains `exclude_types`; new `queue.release` undoes a claim (status→queued, attempts−1). `worker/health.py` holds in-memory `RemoteHealth` + a TTL-gated `/healthz` ping + pure decision helpers. `run_once` catches `RemoteUnavailable` → `release` + mark health unhealthy (not `fail`); a `worker_tick` resolves config, refreshes health, computes `exclude_types`, and calls `run_once`. `media/handlers._video_txn` skips the `FAILED` stamp for `RemoteUnavailable` (network's fault, not the video's).

**Tech Stack:** SQLAlchemy Core (queue SQL), httpx (health ping), pytest.

**Spec:** `docs/superpowers/specs/2026-06-14-remote-ml-processing-design.md` — "Failure handling: pause-the-queue + RemoteUnavailable". Frontend status display is Phase E.

---

## File Structure

- `backend/framewise/jobs/queue.py` (modify) — `claim_next(..., exclude_types=None)`, `release(conn, job_id)`.
- `backend/framewise/worker/health.py` (new) — `RemoteHealth`, `ping_remote`, `refresh_if_due`, `exclude_for`. Pure-ish decision logic + one network call.
- `backend/framewise/worker/loop.py` (modify) — `run_once(..., exclude_types=None, health=None)` + `RemoteUnavailable` handling; `worker_tick` (one iteration); `run_forever` composes it.
- `backend/framewise/media/handlers.py` (modify) — `_video_txn` `RemoteUnavailable` guard.
- Tests: `test_queue_exclude_release.py`, `test_worker_health.py`, `test_worker_remote_unavailable.py`, `test_video_txn_remote_guard.py` (new).

**Conventions:** tests from `backend/` with venv; pytest 9.x — rc authoritative. Commits plain. `JobType.<X>.value` is the string stored in `jobs.type`.

---

## Task 1: `claim_next(exclude_types)` + `release`

**Files:** Modify `backend/framewise/jobs/queue.py`; Test `backend/tests/test_queue_exclude_release.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_queue_exclude_release.py`:
```python
from framewise.contracts.enums import JobType
from framewise.db.models import Base
from framewise.db.session import make_engine, make_session_factory
from framewise.jobs import queue as q


def _engine(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path / 'db.retired embedded database'}")
    Base.metadata.create_all(eng)
    return eng


def test_claim_excludes_types(tmp_path):
    eng = _engine(tmp_path)
    Session = make_session_factory(eng)
    with Session() as s:
        q.enqueue(s, JobType.DETECT_FACES, {"video_id": 1}, priority=10)
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": 1}, priority=20)
        s.commit()
    with eng.connect() as conn:
        job = q.claim_next(conn, "w1", 60, exclude_types={JobType.DETECT_FACES})
        assert job is not None and job["type"] == JobType.SCAN_SOURCE.value


def test_release_requeues_and_undoes_attempt(tmp_path):
    eng = _engine(tmp_path)
    Session = make_session_factory(eng)
    with Session() as s:
        q.enqueue(s, JobType.DETECT_FACES, {"video_id": 1})
        s.commit()
    with eng.connect() as conn:
        job = q.claim_next(conn, "w1", 60)
        assert job["attempts"] == 1
        q.release(conn, job["id"])
        again = q.claim_next(conn, "w1", 60)
        assert again is not None and again["id"] == job["id"]
        assert again["attempts"] == 1  # release decremented, claim re-incremented
```

- [ ] **Step 2: Run → FAIL**

Run: `cd backend && pytest -q tests/test_queue_exclude_release.py`
Expected: FAIL (`claim_next() got an unexpected keyword argument 'exclude_types'`).

- [ ] **Step 3: Edit `claim_next` + add `release`**

In `backend/framewise/jobs/queue.py`, replace the `claim_next` function with this (adds `exclude_types`; the rest is unchanged):
```python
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
    row = conn.execute(text(f"""
        UPDATE jobs
        SET status='running', worker_id=:wid, lease_until=:lease,
            lease_epoch=lease_epoch+1, attempts=attempts+1, started_at=:now
        WHERE id = (SELECT id FROM jobs
                    WHERE status='queued' AND attempts < max_attempts{exclude_sql}
                    ORDER BY priority, id LIMIT 1)
        RETURNING id, type, payload, attempts, lease_epoch
    """), params).fetchone()
    conn.commit()
    if row is None:
        return None
    return {"id": row.id, "type": row.type, "payload": json.loads(row.payload),
            "attempts": row.attempts, "lease_epoch": row.lease_epoch}


def release(conn: Connection, job_id: int) -> None:
    """Return a claimed job to the queue and undo the claim-time attempts bump,
    so an infra outage (RemoteUnavailable) costs zero retry budget."""
    conn.execute(text("""
        UPDATE jobs SET status='queued', attempts=attempts-1,
            worker_id=NULL, lease_until=NULL WHERE id=:i
    """), {"i": job_id})
    conn.commit()
```

- [ ] **Step 4: Run → PASS**

Run: `cd backend && pytest -q tests/test_queue_exclude_release.py`
Expected: PASS (2).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/jobs/queue.py backend/tests/test_queue_exclude_release.py
git commit -m "feat(jobs): claim_next exclude_types + release (Phase D)"
```

---

## Task 2: `_video_txn` `RemoteUnavailable` guard

**Files:** Modify `backend/framewise/media/handlers.py`; Test `backend/tests/test_video_txn_remote_guard.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_video_txn_remote_guard.py`:
```python
import pytest

from framewise.contracts.enums import VideoStatus
from framewise.db.models import Base, Source, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.inference import RemoteUnavailable
from framewise.media.handlers import _video_txn


def _video(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path / 'db.retired embedded database'}")
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="m", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/x/a.mp4", content_hash="h",
                  filename="a.mp4", status=VideoStatus.DETECTING.value)
        s.add(v); s.commit()
        vid = v.id
    return eng, vid


def test_remote_unavailable_does_not_mark_failed(tmp_path):
    eng, vid = _video(tmp_path)
    with eng.connect() as conn:
        with pytest.raises(RemoteUnavailable):
            with _video_txn({"conn": conn}, vid):
                raise RemoteUnavailable("gpu box down")
    Session = make_session_factory(eng)
    with Session() as s:
        assert s.get(Video, vid).status == VideoStatus.DETECTING.value  # NOT failed


def test_other_error_marks_failed(tmp_path):
    eng, vid = _video(tmp_path)
    with eng.connect() as conn:
        with pytest.raises(ValueError):
            with _video_txn({"conn": conn}, vid):
                raise ValueError("real bug")
    Session = make_session_factory(eng)
    with Session() as s:
        assert s.get(Video, vid).status == VideoStatus.FAILED.value
```

- [ ] **Step 2: Run → FAIL**

Run: `cd backend && pytest -q tests/test_video_txn_remote_guard.py`
Expected: FAIL — `test_remote_unavailable_does_not_mark_failed` fails (status is FAILED today).

- [ ] **Step 3: Add the guard**

In `backend/framewise/media/handlers.py`, in `_video_txn`'s `except Exception as exc:` block, wrap the FAILED-stamp so it is skipped for `RemoteUnavailable`. Replace:
```python
    except Exception as exc:
        s.rollback()
        try:
            vf = _video(s, video_id)
            vf.status = VideoStatus.FAILED.value
            vf.error = str(exc)
            s.commit()
        except Exception:
            s.rollback()
        raise
```
with:
```python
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
```

- [ ] **Step 4: Run → PASS**

Run: `cd backend && pytest -q tests/test_video_txn_remote_guard.py`
Expected: PASS (2).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/media/handlers.py backend/tests/test_video_txn_remote_guard.py
git commit -m "feat(media): _video_txn leaves video resumable on RemoteUnavailable (Phase D)"
```

---

## Task 3: `worker/health.py` — health state + decisions

**Files:** Create `backend/framewise/worker/health.py`; Test `backend/tests/test_worker_health.py`

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_worker_health.py`:
```python
from framewise.contracts.enums import JobType
from framewise.faces.backends import MlConfig
from framewise.worker.health import RemoteHealth, exclude_for, refresh_if_due

LOCAL = MlConfig("local", "", "", 60.0, 16)
REMOTE = MlConfig("remote", "http://gpu:8001", "tok", 60.0, 16)


def test_exclude_only_when_remote_and_unhealthy():
    assert exclude_for(LOCAL, RemoteHealth(healthy=False)) == set()
    assert exclude_for(REMOTE, RemoteHealth(healthy=True)) == set()
    assert exclude_for(REMOTE, RemoteHealth(healthy=False)) == {JobType.DETECT_FACES}


def test_refresh_respects_ttl_and_updates():
    h = RemoteHealth(healthy=True, last_checked=100.0)
    pings = []

    def fake_ping(cfg):
        pings.append(cfg)
        return (False, "boom")

    # healthy TTL 30s — at t=120 (only 20s later) no ping
    refresh_if_due(REMOTE, h, now=120.0, ping=fake_ping, healthy_ttl=30, unhealthy_ttl=5)
    assert pings == [] and h.healthy is True
    # at t=131 (31s later) it pings and flips unhealthy
    refresh_if_due(REMOTE, h, now=131.0, ping=fake_ping, healthy_ttl=30, unhealthy_ttl=5)
    assert len(pings) == 1 and h.healthy is False and h.last_error == "boom"
    assert h.last_checked == 131.0
    # now unhealthy TTL 5s — at t=137 (6s later) it pings again
    refresh_if_due(REMOTE, h, now=137.0, ping=fake_ping, healthy_ttl=30, unhealthy_ttl=5)
    assert len(pings) == 2
```

- [ ] **Step 2: Run → FAIL**

Run: `cd backend && pytest -q tests/test_worker_health.py`
Expected: FAIL (`ModuleNotFoundError: framewise.worker.health`).

- [ ] **Step 3: Create `backend/framewise/worker/health.py`**

```python
"""In-memory remote-health state for the worker, plus the pure decisions that
gate GPU work. The worker keeps one RemoteHealth, refreshes it on a TTL (~30s
healthy / ~5s unhealthy), and excludes DETECT_FACES while a configured remote
is down — so videos queue at DETECTING instead of failing."""
from dataclasses import dataclass

from framewise.contracts.enums import JobType


@dataclass
class RemoteHealth:
    healthy: bool = True
    last_checked: float = 0.0
    last_error: str | None = None


def ping_remote(cfg, timeout: float = 5.0) -> tuple[bool, str | None]:
    """GET {remote_uri}/healthz. Returns (healthy, error)."""
    import httpx
    try:
        with httpx.Client(timeout=timeout) as client:
            client.get(f"{cfg.remote_uri.rstrip('/')}/healthz").raise_for_status()
        return True, None
    except Exception as e:  # noqa: BLE001 — any failure means unhealthy
        return False, str(e)


def refresh_if_due(cfg, health: RemoteHealth, now: float, ping=ping_remote,
                   healthy_ttl: float = 30.0, unhealthy_ttl: float = 5.0) -> RemoteHealth:
    """Re-ping the remote when its TTL has elapsed (shorter while unhealthy so
    recovery is detected quickly). Mutates and returns `health`."""
    ttl = healthy_ttl if health.healthy else unhealthy_ttl
    if now - health.last_checked >= ttl:
        health.healthy, health.last_error = ping(cfg)
        health.last_checked = now
    return health


def exclude_for(cfg, health: RemoteHealth) -> set:
    """Job types to exclude from claiming: DETECT_FACES when a remote is
    configured but unhealthy; nothing otherwise (local mode always runs)."""
    if cfg.mode == "remote" and not health.healthy:
        return {JobType.DETECT_FACES}
    return set()
```

- [ ] **Step 4: Run → PASS**

Run: `cd backend && pytest -q tests/test_worker_health.py`
Expected: PASS (2).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/worker/health.py backend/tests/test_worker_health.py
git commit -m "feat(worker): RemoteHealth + TTL refresh + DETECT_FACES exclusion decision (Phase D)"
```

---

## Task 4: `run_once` RemoteUnavailable handling + `worker_tick`

**Files:** Modify `backend/framewise/worker/loop.py`; Test `backend/tests/test_worker_remote_unavailable.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_worker_remote_unavailable.py`:
```python
from framewise.contracts.enums import JobType
from framewise.db.models import Base
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.inference import RemoteUnavailable
from framewise.jobs import queue as q
from framewise.worker import loop
from framewise.worker.health import RemoteHealth
from framewise.worker.registry import HANDLERS


def _engine(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path / 'db.retired embedded database'}")
    Base.metadata.create_all(eng)
    return eng


def test_remote_unavailable_releases_and_flips_health(tmp_path, monkeypatch):
    # Temporarily map the NOOP handler to one that raises RemoteUnavailable
    # (monkeypatch.setitem restores the real handler after the test — no
    # permanent registry pollution).
    def _boom(payload, ctx):
        raise RemoteUnavailable("gpu down")

    monkeypatch.setitem(HANDLERS, JobType.NOOP, _boom)

    eng = _engine(tmp_path)
    with make_session_factory(eng)() as s:
        q.enqueue(s, JobType.NOOP, {"echo": "x"})
        s.commit()
    health = RemoteHealth(healthy=True)
    with eng.connect() as conn:
        assert loop.run_once(conn, "w1", health=health) is True
    # job released (back to queued, attempts undone), health flipped unhealthy
    health2 = RemoteHealth(healthy=True)
    with eng.connect() as conn:
        again = q.claim_next(conn, "w1", 60)
        assert again is not None and again["attempts"] == 1  # released → re-claimable
    assert health.healthy is False and health.last_error == "gpu down"
```
(Note: `JobType.NOOP` exists for the no-op test job — the `create_noop` API route uses it. If a different no-op type name is used in this codebase, substitute it.)

- [ ] **Step 2: Run → FAIL**

Run: `cd backend && pytest -q tests/test_worker_remote_unavailable.py`
Expected: FAIL — `run_once` has no `health` kwarg / treats it as a normal failure.

- [ ] **Step 3: Update `run_once` + add `worker_tick`**

In `backend/framewise/worker/loop.py`:
(a) add imports near the top:
```python
from framewise.faces.inference import RemoteUnavailable
```
(b) change `run_once`'s signature and its `try/except` to handle `RemoteUnavailable` specially:
```python
def run_once(conn: Connection, worker_id: str,
             lease_seconds: int = DEFAULT_LEASE_SECONDS,
             exclude_types: set | None = None, health=None) -> bool:
    job = q.claim_next(conn, worker_id=worker_id, lease_seconds=lease_seconds,
                       exclude_types=exclude_types)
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
    except RemoteUnavailable as exc:
        # Infra outage: hand the job back unpenalized and mark the remote down so
        # the next ticks skip DETECT_FACES until it recovers.
        q.release(conn, job["id"])
        if health is not None:
            health.healthy, health.last_error = False, str(exc)
        log_event(conn, job["type"], f"remote unavailable, released: {exc}",
                  level="warning", job_id=job["id"], video_id=vid)
    except Exception as exc:  # noqa: BLE001
        q.fail(conn, job["id"], str(exc))
        log_event(conn, job["type"], str(exc), level="error", job_id=job["id"], video_id=vid)
    return True
```
(c) add `worker_tick` (one iteration: resolve config, refresh health, gate, run) above `run_forever`:
```python
def worker_tick(engine, worker_id: str, health,
                lease_seconds: int = DEFAULT_LEASE_SECONDS) -> bool:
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
    exclude = exclude_for(cfg, health)
    with engine.connect() as conn:
        return run_once(conn, worker_id=worker_id, lease_seconds=lease_seconds,
                        exclude_types=exclude, health=health)
```
(d) rewrite `run_forever` to own a `RemoteHealth` and call `worker_tick`:
```python
def run_forever(engine, worker_id: str, idle_sleep: float = 0.5,
                reclaim_interval: float = 60.0) -> None:
    from framewise.worker.health import RemoteHealth

    with engine.connect() as conn:
        q.reclaim_orphans(conn, worker_id=worker_id)
    health = RemoteHealth()
    last_reclaim = time.monotonic()
    while True:
        if time.monotonic() - last_reclaim >= reclaim_interval:
            with engine.connect() as conn:
                q.reclaim_orphans(conn)
            last_reclaim = time.monotonic()
        if not worker_tick(engine, worker_id, health):
            time.sleep(idle_sleep)
```

- [ ] **Step 4: Run → PASS**

Run: `cd backend && pytest -q tests/test_worker_remote_unavailable.py`
Expected: PASS (1). (If `JobType.NOOP` isn't the no-op job type, adjust the test to whatever the `create_noop` route enqueues.)

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/worker/loop.py backend/tests/test_worker_remote_unavailable.py
git commit -m "feat(worker): release+pause on RemoteUnavailable; worker_tick gates DETECT_FACES (Phase D)"
```

---

## Task 5: Full backend suite green

- [ ] **Step 1:** `cd backend && python -m pytest tests/ -W ignore >/dev/null 2>&1; echo rc=$?` → `rc=0`. Existing worker/handler tests (`test_worker_handlers.py`, `test_faces_handlers.py`, `test_queue.py`) must stay green — `run_once`'s new kwargs are optional and default to today's behavior (local mode, no exclusions, no health).
- [ ] **Step 2:** Commit only if something needed touching.
