# Framewise — Activity Monitor (captured worker logs + live SSE)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `/activity` screen that shows which video is being processed, what step it's in, recent job history, and a live-tailing raw log — fed by Server-Sent Events. Add a captured worker log stream (a `JobLog` table the worker appends to) and the read/stream endpoints behind it.

**Architecture:** The worker is the single DB writer, so it appends `JobLog` rows at each job's lifecycle boundaries (started / done+duration / failed+error) plus a couple of high-value handler lines (scan → "discovered N videos", detect → "N faces"). A pure `build_activity_snapshot(session, after_log_id)` assembles `{totals, running, recent, logs, last_log_id}`; three endpoints expose it: `GET /api/jobs` (job list), `GET /api/activity` (one-shot snapshot, the polling fallback + the testable core), and `GET /api/activity/stream` (SSE looping the snapshot). The frontend's `useActivityStream` hook consumes SSE via `EventSource` (falling back to polling `/api/activity`) and the Activity screen renders now-processing / recent / a tailing raw-log panel.

**Tech Stack:** FastAPI `StreamingResponse` + `run_in_threadpool` (sync engine off the event loop); SQLAlchemy; React 19 + TanStack Query + browser `EventSource`; MSW + Vitest. No new deps.

**Prerequisites:** Plans 0–6 merged. Backend `cd backend && . .venv/bin/activate`; frontend `cd frontend`. Baseline: `make phase0` green.

---

## Backend facts this builds on (verified)
- `Job` columns: `id, type, payload(json text), status(queued|running|done|failed), priority, attempts, max_attempts, worker_id, lease_until, error, created_at, started_at, finished_at`.
- `worker/loop.py::run_once(conn, worker_id, lease_seconds)` claims a job (commits), runs `handler(payload, {"conn": conn})`, then `q.complete(conn, id)` / `q.fail(conn, id, err)` (each commits). `conn` is a raw SQLAlchemy `Connection`; the queue uses `conn.execute(text(...)); conn.commit()`.
- `JobType` values: `scan_source, probe, thumbnail, sample_frames, detect_faces, embed_faces, recluster, noop`.
- Per-step job payloads carry `video_id` (scan carries `source_id`).
- Routers are included in `api/app.py` as `app.include_router(<mod>.router, prefix="/api")`.

---

## File Structure
```
backend/framewise/db/models.py                         # + JobLog model
backend/framewise/alembic/versions/<rev>_job_logs.py   # CREATE migration
backend/framewise/jobs/logs.py                          # CREATE log_event() + build_activity_snapshot()
backend/framewise/worker/loop.py                        # MODIFY: lifecycle logging
backend/framewise/sources/handler? + faces/handlers.py # MODIFY: 2 info lines
backend/framewise/api/routers/activity.py              # CREATE: /jobs, /activity, /activity/stream, /jobs/logs
backend/framewise/api/app.py                           # include activity router
backend/tests/test_job_logs.py test_activity_api.py test_worker_logging.py
frontend/src/lib/api/models.ts client.ts               # + types/fetchers
frontend/src/lib/useActivityStream.ts                  # CREATE hook
frontend/src/app/Activity.tsx                          # CREATE screen
frontend/src/app/routes.tsx Shell.tsx                  # + route + nav
frontend/src/mocks/handlers.ts                         # + handlers
+ sibling __tests__
```

---

## Task 1: `JobLog` model + migration

**Files:** Modify `backend/framewise/db/models.py`; Create a migration; Create `backend/tests/test_job_logs.py`

- [ ] **Step 1: Add the model** to `backend/framewise/db/models.py` (after `Job`):

```python
class JobLog(Base):
    __tablename__ = "job_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int | None] = mapped_column(default=None, index=True)
    video_id: Mapped[int | None] = mapped_column(default=None, index=True)
    kind: Mapped[str] = mapped_column(String, default="")     # job type / step
    level: Mapped[str] = mapped_column(String, default="info")  # info|warn|error
    message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
```
(No FK constraints — logs are append-only telemetry and must survive even if a job/video row is later removed. `id` is the monotonic stream cursor.)

- [ ] **Step 2: Create the migration** — `backend/framewise/alembic/versions/d4e5f6a7b8c9_job_logs.py` (set `down_revision` to the current head — find it with `cd backend && . .venv/bin/activate && alembic heads`):

```python
"""job_logs

Revision ID: d4e5f6a7b8c9
Revises: <CURRENT_HEAD>
Create Date: 2026-06-07 00:00:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, Sequence[str], None] = '<CURRENT_HEAD>'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'job_logs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('job_id', sa.Integer(), nullable=True),
        sa.Column('video_id', sa.Integer(), nullable=True),
        sa.Column('kind', sa.String(), nullable=False),
        sa.Column('level', sa.String(), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_job_logs_job_id', 'job_logs', ['job_id'])
    op.create_index('ix_job_logs_video_id', 'job_logs', ['video_id'])


def downgrade() -> None:
    op.drop_index('ix_job_logs_video_id', table_name='job_logs')
    op.drop_index('ix_job_logs_job_id', table_name='job_logs')
    op.drop_table('job_logs')
```

- [ ] **Step 3: Test the migration head** — `backend/tests/test_job_logs.py` (first half):

```python
import subprocess, sys
from pathlib import Path
from sqlalchemy import create_engine, inspect

BACKEND = Path(__file__).resolve().parents[1]


def test_job_logs_migration(tmp_path):
    db = tmp_path / "m.db"
    subprocess.run([sys.executable, "-m", "alembic", "-x", f"url=retired embedded database:///{db}", "upgrade", "head"],
                   cwd=BACKEND, check=True)
    insp = inspect(create_engine(f"retired embedded database:///{db}"))
    assert "job_logs" in insp.get_table_names()
    cols = {c["name"] for c in insp.get_columns("job_logs")}
    assert {"id", "job_id", "video_id", "kind", "level", "message", "created_at"} <= cols
```

- [ ] **Step 4: Run** — `pytest tests/test_job_logs.py -v --tb=short` (migration test PASS). Confirm `alembic upgrade head` runs cleanly.

- [ ] **Step 5: Commit**
```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add backend/framewise/db/models.py backend/framewise/alembic/versions/d4e5f6a7b8c9_job_logs.py backend/tests/test_job_logs.py
git commit -m "feat(activity): JobLog table + migration"
```

---

## Task 2: `log_event()` + `build_activity_snapshot()`

**Files:** Create `backend/framewise/jobs/logs.py`; Append to `backend/tests/test_job_logs.py`

- [ ] **Step 1: Implement** — `backend/framewise/jobs/logs.py`:

```python
"""Worker-written processing telemetry (JobLog) + the activity snapshot the
monitor reads. The worker is the single DB writer, so log_event commits a row
on its Connection at job-lifecycle boundaries."""
import json
from datetime import datetime, timezone

from sqlalchemy import text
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


def _job_dict(row, filenames: dict[int, str]) -> dict:
    try:
        payload = json.loads(row.payload or "{}")
    except (ValueError, TypeError):
        payload = {}
    vid = payload.get("video_id")
    return {"id": row.id, "type": row.type, "status": row.status,
            "attempts": row.attempts, "error": row.error,
            "video_id": vid, "filename": filenames.get(vid),
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "finished_at": row.finished_at.isoformat() if row.finished_at else None}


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
    from sqlalchemy import select
    return {i: fn for i, fn in session.execute(
        select(Video.id, Video.filename).where(Video.id.in_(ids))).all()}


def build_activity_snapshot(session: Session, after_log_id: int = 0,
                            recent_limit: int = 40, log_limit: int = 200) -> dict:
    """Assemble the monitor payload: totals, running jobs, recent finished/failed
    jobs, and JobLog lines with id > after_log_id (the stream cursor)."""
    from sqlalchemy import select, func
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
                  "created_at": g.created_at.isoformat() if g.created_at else None}
                 for g in logs],
        "last_log_id": last_id,
    }
```

- [ ] **Step 2: Test** — append to `backend/tests/test_job_logs.py`:

```python
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, Job
from framewise.jobs.logs import log_event, build_activity_snapshot


def _setup(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'a.db'}"); Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def test_log_event_writes_and_snapshot_cursors(tmp_path):
    eng, Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="clip.mp4"); s.add(v); s.flush()
        vid = v.id
        s.add(Job(type="probe", payload=f'{{"video_id": {vid}}}', status="running", started_at=v.added_at))
        s.add(Job(type="thumbnail", payload=f'{{"video_id": {vid}}}', status="done", finished_at=v.added_at))
        s.commit()
    with eng.connect() as conn:
        log_event(conn, "probe", "started", video_id=vid, job_id=1)
        log_event(conn, "probe", "boom", level="error", video_id=vid, job_id=1)
    with Session() as s:
        snap = build_activity_snapshot(s, after_log_id=0)
        assert snap["totals"]["running"] == 1 and snap["totals"]["done"] == 1
        assert snap["running"][0]["filename"] == "clip.mp4" and snap["running"][0]["type"] == "probe"
        assert [l["message"] for l in snap["logs"]] == ["started", "boom"]
        assert snap["logs"][1]["level"] == "error"
        cursor = snap["last_log_id"]
        # cursoring returns only new logs
        assert build_activity_snapshot(s, after_log_id=cursor)["logs"] == []
```

- [ ] **Step 3: Run** — `pytest tests/test_job_logs.py -v --tb=short` PASS.

- [ ] **Step 4: Commit**
```bash
git add backend/framewise/jobs/logs.py backend/tests/test_job_logs.py
git commit -m "feat(activity): log_event() + build_activity_snapshot()"
```

---

## Task 3: Worker lifecycle logging + handler info lines

**Files:** Modify `backend/framewise/worker/loop.py`, `backend/framewise/faces/handlers.py`, the scan-source handler; Create `backend/tests/test_worker_logging.py`

- [ ] **Step 1: Instrument `run_once`** — `backend/framewise/worker/loop.py`:

```python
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
```
(`run_forever` unchanged. NOTE: the handler `ctx` dict gains `job_id`/`video_id`; existing handlers ignore extra keys, so this is backward-compatible — verify no handler unpacks `ctx` strictly.)

- [ ] **Step 2: Two high-value handler lines.** In `backend/framewise/faces/handlers.py`, where DETECT_FACES finishes a frame/video, after counting detected faces add (using the ctx conn):

```python
from framewise.jobs.logs import log_event
# ...inside the detect handler, after faces are stored, with `ctx` and a `count`:
log_event(ctx["conn"], "detect_faces", f"detected {count} face(s)",
          job_id=ctx.get("job_id"), video_id=ctx.get("video_id"))
```
And in the SCAN_SOURCE handler (find it — likely `framewise/sources/` or a media handler), after enqueuing child jobs:
```python
from framewise.jobs.logs import log_event
log_event(ctx["conn"], "scan_source", f"discovered {n} video(s)", job_id=ctx.get("job_id"))
```
Adapt variable names to the real handler code. If a handler's signature doesn't receive `ctx` with `conn`, skip that one line (the run_once lifecycle logging already covers it) and note it — do NOT contort handler signatures.

- [ ] **Step 3: Test** — `backend/tests/test_worker_logging.py`:

```python
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, JobLog
from framewise.contracts.enums import JobType, VideoStatus
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
import framewise.media.handlers as H
import framewise.faces.handlers  # noqa: F401


def test_pipeline_writes_lifecycle_logs(tmp_path, video_clip, monkeypatch):
    data = tmp_path / "data"; monkeypatch.setattr(H, "DATA_DIR", data)
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    srcdir = tmp_path / "lib"; srcdir.mkdir()
    (video_clip("one.mp4", seconds=1)).rename(srcdir / "one.mp4")
    with Session() as s:
        src = Source(label="lib", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()
    with eng.connect() as conn:
        for _ in range(500):
            if not run_once(conn, "w1"):
                break
    with Session() as s:
        logs = list(s.scalars(select(JobLog).order_by(JobLog.id)))
        kinds = {g.kind for g in logs}
        # every step logged a 'started' and a 'done' lifecycle line
        assert "probe" in kinds and "scan_source" in kinds
        started = [g for g in logs if g.message == "started"]
        done = [g for g in logs if g.message.startswith("done in")]
        assert len(started) >= 3 and len(done) >= 3
        # a video_id is attached to per-video steps
        assert any(g.video_id is not None for g in logs)
```

- [ ] **Step 4: Run** — `pytest tests/test_worker_logging.py tests/test_pipeline_integration.py -v --tb=short` PASS (the integration test must still pass — confirms the ctx change is backward-compatible).

- [ ] **Step 5: Commit**
```bash
git add backend/framewise/worker/loop.py backend/framewise/faces/handlers.py backend/framewise/sources backend/tests/test_worker_logging.py
git commit -m "feat(activity): worker writes job lifecycle + handler logs to JobLog"
```

---

## Task 4: Activity endpoints (`/jobs`, `/activity`, `/jobs/logs`, SSE `/activity/stream`)

**Files:** Create `backend/framewise/api/routers/activity.py`; Modify `backend/framewise/api/app.py`; Create `backend/tests/test_activity_api.py`

- [ ] **Step 1: Implement the router** — `backend/framewise/api/routers/activity.py`:

```python
import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok
from framewise.db.session import make_session_factory
from framewise.jobs.logs import build_activity_snapshot

router = APIRouter()


def _snapshot(after_id: int) -> dict:
    with make_session_factory(get_engine())() as s:
        return build_activity_snapshot(s, after_log_id=after_id)


@router.get("/activity")
def activity(after_id: int = 0):
    """One-shot monitor snapshot (also the SSE fallback + the testable core)."""
    return ok(_snapshot(after_id))


@router.get("/jobs")
def jobs():
    """Running-first + recent jobs (the snapshot minus logs)."""
    snap = _snapshot(0)
    return ok({"running": snap["running"], "recent": snap["recent"], "totals": snap["totals"]})


@router.get("/jobs/logs")
def job_logs(after_id: int = 0):
    snap = _snapshot(after_id)
    return ok({"logs": snap["logs"], "last_log_id": snap["last_log_id"]})


@router.get("/activity/stream")
async def activity_stream(request: Request, after_id: int = 0):
    async def gen():
        last = after_id
        while True:
            if await request.is_disconnected():
                break
            snap = await run_in_threadpool(_snapshot, last)
            last = snap["last_log_id"]
            yield f"data: {json.dumps(snap)}\n\n"
            await asyncio.sleep(1.0)
    return StreamingResponse(
        gen(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive",
                 "X-Accel-Buffering": "no"})
```
NOTE: the first frame is yielded BEFORE the first `sleep`, so a client (and the test) gets data immediately. `/activity/stream` is a GET → passes the host/origin guard. Do NOT pass `serve_spa` concerns — this is an `/api` route.

- [ ] **Step 2: Include the router** — in `backend/framewise/api/app.py`, after the others:
```python
    from framewise.api.routers import activity as activity_router
    app.include_router(activity_router.router, prefix="/api")
```

- [ ] **Step 3: Test** — `backend/tests/test_activity_api.py`:

```python
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, Job, JobLog
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "m")); (tmp_path / "m").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed(eng):
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="clip.mp4"); s.add(v); s.flush()
        s.add(Job(type="probe", payload=f'{{"video_id": {v.id}}}', status="running"))
        s.add(JobLog(job_id=1, video_id=v.id, kind="probe", level="info", message="started"))
        s.add(JobLog(job_id=1, video_id=v.id, kind="probe", level="error", message="boom"))
        s.commit()


def test_activity_snapshot_and_jobs(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path); _seed(eng)
    try:
        a = client.get("/api/activity").json()["data"]
        assert a["totals"]["running"] == 1
        assert a["running"][0]["filename"] == "clip.mp4"
        assert [l["message"] for l in a["logs"]] == ["started", "boom"]
        j = client.get("/api/jobs").json()["data"]
        assert j["running"][0]["type"] == "probe" and "logs" not in j
    finally:
        get_engine.cache_clear()


def test_logs_cursor(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path); _seed(eng)
    try:
        first = client.get("/api/jobs/logs").json()["data"]
        assert len(first["logs"]) == 2
        nxt = client.get(f"/api/jobs/logs?after_id={first['last_log_id']}").json()["data"]
        assert nxt["logs"] == []
    finally:
        get_engine.cache_clear()


def test_stream_sends_an_event(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path); _seed(eng)
    try:
        with client.stream("GET", "/api/activity/stream") as r:
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/event-stream")
            for line in r.iter_lines():
                if line.startswith("data: "):
                    import json
                    snap = json.loads(line[len("data: "):])
                    assert snap["totals"]["running"] == 1
                    break  # got the first frame; closing the stream cancels the generator
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 4: Run + regen contract** — `pytest tests/test_activity_api.py -v --tb=short` PASS; `pytest -q` (full backend green); `python scripts/export_openapi.py`; `cd ../frontend && npx openapi-typescript ../openapi.json -o src/lib/api/types.ts && npx tsc --noEmit`. If the contract/schemathesis test flags the SSE route (non-JSON), it already documents `/api/*`; if it errors on the streaming response, add `include_in_schema=False` to the `/activity/stream` decorator.

- [ ] **Step 5: Commit**
```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add backend/framewise/api/routers/activity.py backend/framewise/api/app.py backend/tests/test_activity_api.py openapi.json frontend/src/lib/api/types.ts
git commit -m "feat(activity): /jobs, /activity snapshot, /jobs/logs, SSE /activity/stream"
```

---

## Task 5: Frontend API layer (types + fetchers + MSW)

**Files:** Modify `frontend/src/lib/api/models.ts`, `frontend/src/lib/api/client.ts`, `frontend/src/mocks/handlers.ts`; Create `frontend/src/lib/api/__tests__/activity.test.ts`

- [ ] **Step 1: Types** — add to `models.ts`:
```typescript
export interface JobRow {
  id: number; type: string; status: string; attempts: number;
  error: string | null; video_id: number | null; filename: string | null;
  created_at: string | null; started_at: string | null; finished_at: string | null;
}
export interface LogLine {
  id: number; job_id: number | null; video_id: number | null;
  kind: string; level: string; message: string; created_at: string | null;
}
export interface ActivitySnapshot {
  totals: { queued: number; running: number; done: number; failed: number };
  running: JobRow[]; recent: JobRow[]; logs: LogLine[]; last_log_id: number;
}
```

- [ ] **Step 2: Fetchers** — append to `client.ts`:
```typescript
import type { ActivitySnapshot } from "./models";

export function fetchActivity(afterId = 0) {
  return apiGet<ActivitySnapshot>(`/activity?after_id=${afterId}`);
}
export const qkActivity = ["activity"] as const;
```

- [ ] **Step 3: MSW** — add to `handlers.ts`:
```typescript
  http.get("/api/activity", () =>
    HttpResponse.json({ ok: true, data: {
      totals: { queued: 1, running: 1, done: 3, failed: 0 },
      running: [{ id: 9, type: "detect_faces", status: "running", attempts: 1, error: null,
                  video_id: 1, filename: "clip.mp4", created_at: null, started_at: null, finished_at: null }],
      recent: [{ id: 8, type: "probe", status: "done", attempts: 1, error: null,
                 video_id: 1, filename: "clip.mp4", created_at: null, started_at: null, finished_at: "x" }],
      logs: [{ id: 1, job_id: 9, video_id: 1, kind: "detect_faces", level: "info",
               message: "detected 5 face(s)", created_at: null }],
      last_log_id: 1,
    } })),
```

- [ ] **Step 4: Test** — `frontend/src/lib/api/__tests__/activity.test.ts`:
```typescript
import { expect, test } from "vitest";
import { fetchActivity } from "../client";

test("fetchActivity returns the snapshot", async () => {
  const snap = await fetchActivity();
  expect(snap.totals.running).toBe(1);
  expect(snap.running[0].filename).toBe("clip.mp4");
  expect(snap.logs[0].message).toMatch(/detected/);
});
```

- [ ] **Step 5: Run** — `npx vitest run src/lib` PASS; `npx tsc --noEmit`. Commit:
```bash
git add frontend/src/lib/api/models.ts frontend/src/lib/api/client.ts frontend/src/mocks/handlers.ts frontend/src/lib/api/__tests__/activity.test.ts
git commit -m "feat(fe): activity types + fetchActivity + MSW"
```

---

## Task 6: `useActivityStream` hook (SSE + polling fallback)

**Files:** Create `frontend/src/lib/useActivityStream.ts`, `frontend/src/lib/__tests__/useActivityStream.test.tsx`

- [ ] **Step 1: Implement** — `frontend/src/lib/useActivityStream.ts`:

```typescript
import { useEffect, useRef, useState } from "react";
import type { ActivitySnapshot, JobRow, LogLine } from "./api/models";
import { fetchActivity } from "./api/client";

const LOG_CAP = 500;

export interface ActivityState {
  totals: ActivitySnapshot["totals"];
  running: JobRow[];
  recent: JobRow[];
  logs: LogLine[];        // accumulated, newest last, capped
  connected: boolean;
}

const EMPTY: ActivityState = {
  totals: { queued: 0, running: 0, done: 0, failed: 0 },
  running: [], recent: [], logs: [], connected: false,
};

export function useActivityStream(): ActivityState {
  const [state, setState] = useState<ActivityState>(EMPTY);
  const lastId = useRef(0);

  useEffect(() => {
    let es: EventSource | null = null;
    let poll: ReturnType<typeof setInterval> | null = null;
    let cancelled = false;

    function apply(snap: ActivitySnapshot, connected: boolean) {
      lastId.current = Math.max(lastId.current, snap.last_log_id);
      setState((prev) => ({
        totals: snap.totals, running: snap.running, recent: snap.recent,
        connected,
        logs: snap.logs.length ? [...prev.logs, ...snap.logs].slice(-LOG_CAP) : prev.logs,
      }));
    }

    function startPolling() {
      if (poll) return;
      const tick = () => { void fetchActivity(lastId.current).then((s) => !cancelled && apply(s, false)); };
      tick();
      poll = setInterval(tick, 2000);
    }

    if (typeof EventSource !== "undefined") {
      es = new EventSource("/api/activity/stream");
      es.onmessage = (e) => { if (!cancelled) apply(JSON.parse(e.data) as ActivitySnapshot, true); };
      es.onerror = () => { es?.close(); es = null; if (!cancelled) startPolling(); };
    } else {
      startPolling();
    }

    return () => {
      cancelled = true;
      es?.close();
      if (poll) clearInterval(poll);
    };
  }, []);

  return state;
}
```

- [ ] **Step 2: Test** (mock EventSource — jsdom has none) — `frontend/src/lib/__tests__/useActivityStream.test.tsx`:

```typescript
import { renderHook, act, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useActivityStream } from "../useActivityStream";

class MockES {
  static last: MockES | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  url: string; closed = false;
  constructor(url: string) { this.url = url; MockES.last = this; }
  close() { this.closed = true; }
  emit(data: unknown) { this.onmessage?.({ data: JSON.stringify(data) }); }
}

beforeEach(() => { (globalThis as unknown as { EventSource: unknown }).EventSource = MockES; });
afterEach(() => { delete (globalThis as unknown as { EventSource?: unknown }).EventSource; });

const snap = (over = {}) => ({
  totals: { queued: 0, running: 1, done: 0, failed: 0 },
  running: [], recent: [],
  logs: [{ id: 1, job_id: 1, video_id: 1, kind: "probe", level: "info", message: "started", created_at: null }],
  last_log_id: 1, ...over,
});

test("subscribes to SSE and accumulates logs", async () => {
  const { result } = renderHook(() => useActivityStream());
  expect(MockES.last?.url).toBe("/api/activity/stream");
  act(() => { MockES.last!.emit(snap()); });
  await waitFor(() => expect(result.current.connected).toBe(true));
  expect(result.current.logs.map((l) => l.message)).toEqual(["started"]);
  // a second frame appends, deduped by cursor on the server; here just appends new logs
  act(() => { MockES.last!.emit(snap({ logs: [{ id: 2, job_id: 1, video_id: 1, kind: "probe",
    level: "info", message: "done in 1s", created_at: null }], last_log_id: 2 })); });
  await waitFor(() => expect(result.current.logs.length).toBe(2));
});
```

- [ ] **Step 3: Run** — `npx vitest run src/lib/__tests__/useActivityStream.test.tsx` PASS; `npx tsc --noEmit`. Commit:
```bash
git add frontend/src/lib/useActivityStream.ts frontend/src/lib/__tests__/useActivityStream.test.tsx
git commit -m "feat(fe): useActivityStream hook (EventSource + polling fallback)"
```

---

## Task 7: Activity screen + route + nav

**Files:** Create `frontend/src/app/Activity.tsx`, `frontend/src/app/__tests__/Activity.test.tsx`; Modify `frontend/src/app/routes.tsx`, `frontend/src/app/Shell.tsx`

- [ ] **Step 1: Implement** — `frontend/src/app/Activity.tsx`:

```typescript
import { useEffect, useRef, useState } from "react";
import { useActivityStream } from "../lib/useActivityStream";
import { formatDuration } from "../lib/format";

const LEVEL = { error: "text-red-400", warn: "text-amber-300", info: "opacity-80" } as Record<string, string>;

function elapsed(startedAt: string | null): string {
  if (!startedAt) return "";
  const s = (Date.now() - new Date(startedAt).getTime()) / 1000;
  return s >= 0 ? formatDuration(s) : "";
}

export function Activity() {
  const { totals, running, recent, logs, connected } = useActivityStream();
  const [autoscroll, setAutoscroll] = useState(true);
  const logRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (autoscroll && logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [logs, autoscroll]);

  return (
    <div data-testid="activity" className="space-y-6 max-w-5xl">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-bold">Activity</h1>
        <span className={`text-xs px-2 py-0.5 rounded ${connected ? "bg-accent text-black" : "bg-surface opacity-60"}`}>
          {connected ? "live" : "polling"}
        </span>
        <span className="ml-auto text-xs opacity-70">
          {totals.running} running · {totals.queued} queued · {totals.done} done · <span className={totals.failed ? "text-red-400" : ""}>{totals.failed} failed</span>
        </span>
      </div>

      <section>
        <h2 className="text-sm font-semibold mb-2 opacity-80">Now processing</h2>
        {running.length === 0 ? <p className="text-sm opacity-50">Idle.</p> : (
          <ul className="space-y-1">
            {running.map((j) => (
              <li key={j.id} className="flex items-center gap-3 bg-surface rounded px-3 py-2 text-sm">
                <span className="inline-block w-2 h-2 rounded-full bg-accent animate-pulse" />
                <span className="font-medium">{j.type}</span>
                <span className="truncate opacity-80">{j.filename ?? (j.video_id ? `video ${j.video_id}` : "—")}</span>
                <span className="ml-auto opacity-50">{elapsed(j.started_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h2 className="text-sm font-semibold mb-2 opacity-80">Recent</h2>
        <div className="text-sm divide-y divide-white/5">
          {recent.map((j) => (
            <div key={j.id} className="flex items-center gap-3 py-1.5">
              <span className="w-28 shrink-0">{j.type}</span>
              <span className="truncate flex-1 opacity-80">{j.filename ?? "—"}</span>
              <span className={`w-16 shrink-0 ${j.status === "failed" ? "text-red-400" : "opacity-60"}`}>{j.status}</span>
              {j.error && <span className="truncate max-w-[40%] text-red-400/80" title={j.error}>{j.error}</span>}
            </div>
          ))}
          {recent.length === 0 && <p className="opacity-50 py-1.5">No finished jobs yet.</p>}
        </div>
      </section>

      <section>
        <div className="flex items-center gap-2 mb-2">
          <h2 className="text-sm font-semibold opacity-80">Raw logs</h2>
          <label className="ml-auto text-xs flex items-center gap-1 opacity-70">
            <input type="checkbox" checked={autoscroll} onChange={(e) => setAutoscroll(e.target.checked)} />
            auto-scroll
          </label>
        </div>
        <div ref={logRef} data-testid="log-panel"
          className="h-72 overflow-auto bg-black/50 rounded p-2 font-mono text-xs leading-relaxed">
          {logs.length === 0 ? <p className="opacity-40">Waiting for activity…</p> : logs.map((l) => (
            <div key={l.id} className={LEVEL[l.level] ?? "opacity-80"}>
              <span className="opacity-40">{l.created_at?.slice(11, 19) ?? ""}</span>{" "}
              <span className="text-accent">{l.kind}</span>{" "}
              {l.video_id ? <span className="opacity-50">v{l.video_id} </span> : null}
              {l.message}
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
```

- [ ] **Step 2: Route + nav** — in `frontend/src/app/routes.tsx` add `import { Activity } from "./Activity";` and `{ path: "activity", element: <Activity /> }`. In `frontend/src/app/Shell.tsx` add `<NavLink to="/activity" className={link}>Activity</NavLink>` (after Review).

- [ ] **Step 3: Test** — `frontend/src/app/__tests__/Activity.test.tsx`:

```typescript
import { render, screen, act } from "@testing-library/react";
import { afterEach, beforeEach, expect, test } from "vitest";
import { Activity } from "../Activity";

class MockES {
  static last: MockES | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(_url: string) { MockES.last = this; }
  close() {}
  emit(d: unknown) { this.onmessage?.({ data: JSON.stringify(d) }); }
}
beforeEach(() => { (globalThis as unknown as { EventSource: unknown }).EventSource = MockES; });
afterEach(() => { delete (globalThis as unknown as { EventSource?: unknown }).EventSource; });

test("renders running job + raw log line from the stream", () => {
  render(<Activity />);
  act(() => MockES.last!.emit({
    totals: { queued: 0, running: 1, done: 2, failed: 1 },
    running: [{ id: 9, type: "detect_faces", status: "running", attempts: 1, error: null,
                video_id: 1, filename: "clip.mp4", created_at: null, started_at: null, finished_at: null }],
    recent: [{ id: 8, type: "probe", status: "failed", attempts: 3, error: "ffmpeg boom",
               video_id: 1, filename: "clip.mp4", created_at: null, started_at: null, finished_at: "x" }],
    logs: [{ id: 1, job_id: 9, video_id: 1, kind: "detect_faces", level: "info",
             message: "detected 5 face(s)", created_at: "2026-06-07T01:02:03Z" }],
    last_log_id: 1,
  }));
  expect(screen.getByText("detect_faces")).toBeInTheDocument();      // now-processing
  expect(screen.getByText("clip.mp4")).toBeInTheDocument();
  expect(screen.getByText(/detected 5 face/)).toBeInTheDocument();   // raw log
  expect(screen.getByText("ffmpeg boom")).toBeInTheDocument();       // recent failure error
  expect(screen.getByText("live")).toBeInTheDocument();
});
```

- [ ] **Step 4: Run** — `npx vitest run` (ALL green), `npx tsc --noEmit`, `npm run build`. Commit:
```bash
git add frontend/src/app/Activity.tsx frontend/src/app/__tests__/Activity.test.tsx frontend/src/app/routes.tsx frontend/src/app/Shell.tsx
git commit -m "feat(fe): Activity monitor screen (now-processing, recent, live raw logs)"
```

---

## Task 8: Update handoff doc

**Files:** Modify `docs/superpowers/plans/phase-0-handoff.md`

- [ ] **Step 1:** Add an "Activity monitor delivered" note: `JobLog` table + `log_event()`; worker writes job lifecycle (started/done/failed) + handler info lines; `GET /api/jobs`, `/api/activity` (snapshot), `/api/jobs/logs?after_id=` (cursor), SSE `/api/activity/stream`; `useActivityStream` (EventSource + polling fallback); `/activity` screen (now-processing / recent / live raw-log tail). Carry-forward: logs are unbounded (no retention/rotation — add a periodic prune); SSE does per-client DB polling every 1s (fine for personal use); deeper per-step sub-progress (e.g. ffmpeg stderr streaming) not captured — only lifecycle + a couple handler lines.

- [ ] **Step 2: Commit**
```bash
git add docs/superpowers/plans/phase-0-handoff.md
git commit -m "docs: mark Activity monitor delivered"
```

---

## Self-Review
**Spec coverage (the approved design):**
- Which video / what step is processing → `running[]` (type=step, filename) on `/activity` + Now-processing section ✓
- Step history → `recent[]` table ✓
- Raw logs → `JobLog` written by the worker + live raw-log panel ✓
- Live via SSE → `/api/activity/stream` + `useActivityStream` EventSource, polling fallback ✓

**Deliberate scope (documented):** lifecycle + 2 handler log lines (not full per-step stdout); no log retention/prune yet; per-client 1s SSE poll.

**Placeholder scan:** all code complete. The two genuinely repo-specific bits are flagged for the implementer: the migration `down_revision` (= current `alembic heads`), and the exact insertion points for the 2 handler log lines (skip a line rather than contort a handler signature). No other TBDs.

**Type/path consistency:** `JobLog(id,job_id,video_id,kind,level,message,created_at)` matches the model, migration, `log_event`, snapshot, API JSON, FE `LogLine`, and the tests. `build_activity_snapshot(session, after_log_id)` shape == FE `ActivitySnapshot`. `run_once` passes `ctx={"conn","job_id","video_id"}` (superset; backward-compatible). SSE frame `data: <ActivitySnapshot>` consumed by `useActivityStream`. Routes add `/activity`; Shell adds the nav link.
