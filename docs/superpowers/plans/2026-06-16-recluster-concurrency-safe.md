# Concurrency-safe recluster Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Make the `RECLUSTER` job safe under multiple concurrent workers (Postgres) — it currently re-clusters the whole face set and assumes a single serial worker, so N workers run it in parallel and clobber each other (the bug: one person fragmented into many clusters, 75% orphaned clusters).

**Architecture:** Two runtime changes, no schema migration. (1) **Serialize execution** — `recluster_job` takes a Postgres transaction-scoped advisory lock (`pg_advisory_xact_lock`) before its body (recluster + auto_merge + heroes + READY-flip), so at most one runs at a time; retired embedded database needs nothing (single writer). (2) **Coalesce enqueue** — `detect_faces` enqueues `RECLUSTER` only if none is already `queued`, collapsing the per-video burst (272) into a small handful, the last of which runs after the final detect and clusters the full set. Together: correct under concurrency + far fewer reclusters (the O(N²) win).

**Tech Stack:** Python 3.12, SQLAlchemy 2, Postgres (psycopg v3), pytest 9.x.

**Background:** `recluster()` (faces/cluster.py) clusters faces with `person_id IS NULL` into new Person+FaceCluster rows. Concurrent reclusters each load the same unassigned faces and each create persons/clusters for them → duplicates + orphans. `recluster_job` (faces/handlers.py) also does `auto_merge_persons`, `compute_cluster_heroes`, and a global `CLUSTERING→READY` flip — all of which assume serial execution (the code even says so).

---

## Conventions

- Backend tests run from `backend/` with the venv: `/Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend/.venv/bin/python -m pytest -q tests/<file>` (uv-managed venv, no pip). pytest 9.x — exit code authoritative.
- Postgres-backed test uses `FRAMEWISE_TEST_DATABASE_URL="postgresql+psycopg://framewise:framewise@localhost:5432/framewise_test"` (running container); it SKIPS without it.
- Commits PLAIN — no co-author / AI-attribution footer.

---

## Task 1: `enqueue_coalesced` queue helper

**Files:**
- Modify: `backend/framewise/jobs/queue.py`
- Test: `backend/tests/test_queue.py` (append) or new `backend/tests/test_queue_coalesce.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_queue_coalesce.py`:
```python
from sqlalchemy import text
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base
from framewise.jobs import queue as q
from framewise.contracts.enums import JobType


def _session(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path}/db.retired embedded database"); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_enqueue_coalesced_skips_when_one_queued(tmp_path):
    Session = _session(tmp_path)
    with Session() as s:
        a = q.enqueue_coalesced(s, JobType.RECLUSTER, {"reason": "v1"}); s.commit()
        b = q.enqueue_coalesced(s, JobType.RECLUSTER, {"reason": "v2"}); s.commit()
        assert a is not None and b is None              # second coalesced away
        n = s.execute(text("SELECT count(*) FROM jobs WHERE type='recluster' AND status='queued'")).scalar()
        assert n == 1


def test_enqueue_coalesced_enqueues_again_once_not_queued(tmp_path):
    Session = _session(tmp_path)
    with Session() as s:
        q.enqueue_coalesced(s, JobType.RECLUSTER, {"reason": "v1"}); s.commit()
        # simulate the queued one moving to running -> a new one is allowed
        s.execute(text("UPDATE jobs SET status='running' WHERE type='recluster'")); s.commit()
        b = q.enqueue_coalesced(s, JobType.RECLUSTER, {"reason": "v2"}); s.commit()
        assert b is not None
        n = s.execute(text("SELECT count(*) FROM jobs WHERE type='recluster' AND status='queued'")).scalar()
        assert n == 1
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_queue_coalesce.py`
Expected: FAIL with `AttributeError: module 'framewise.jobs.queue' has no attribute 'enqueue_coalesced'`.

- [ ] **Step 3: Add the helper to `queue.py`**

After `enqueue(...)` in `backend/framewise/jobs/queue.py`:
```python
def enqueue_coalesced(session: Session, job_type: JobType, payload: dict,
                      priority: int = 100) -> Job | None:
    """Enqueue only if no job of this type is already QUEUED. Collapses bursty
    re-enqueues (e.g. a per-video RECLUSTER fired after every video) into a
    single pending job. A job already RUNNING does not block a new enqueue —
    the new one will cluster faces added after that run started."""
    exists = session.execute(
        text("SELECT 1 FROM jobs WHERE type=:t AND status='queued' LIMIT 1"),
        {"t": job_type.value}).first()
    if exists:
        return None
    return enqueue(session, job_type, payload, priority)
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_queue_coalesce.py`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/jobs/queue.py backend/tests/test_queue_coalesce.py
git commit -m "feat(jobs): enqueue_coalesced (skip if a job of the type is already queued)"
```

---

## Task 2: Coalesce the per-video RECLUSTER enqueue

**Files:**
- Modify: `backend/framewise/faces/handlers.py` (detect_faces tail, ~line 84)
- Test: existing `backend/tests/test_faces_handlers.py` / `test_pipeline_integration.py` (regression)

- [ ] **Step 1: Baseline**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_faces_handlers.py tests/test_pipeline_integration.py`
Expected: PASS. If not, STOP / report BLOCKED.

- [ ] **Step 2: Switch the enqueue to coalesced**

In `backend/framewise/faces/handlers.py`, in `detect_faces`, change:
```python
        q.enqueue(s, JobType.RECLUSTER, {"reason": f"video:{v.id}"}, priority=50)
```
to:
```python
        q.enqueue_coalesced(s, JobType.RECLUSTER, {"reason": f"video:{v.id}"}, priority=50)
```
(Leave `assign_online(s, v.id)` and the `v.status = CLUSTERING` line unchanged.)

- [ ] **Step 3: Run regression**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_faces_handlers.py tests/test_pipeline_integration.py`
Expected: PASS — a single video still ends READY (its detect enqueues one recluster, which runs). The pipeline integration test (multi-video) still clusters correctly.

- [ ] **Step 4: Commit**

```bash
git add backend/framewise/faces/handlers.py
git commit -m "fix(faces): coalesce per-video RECLUSTER enqueue (collapses the 272-recluster burst)"
```

---

## Task 3: Serialize recluster execution with a Postgres advisory lock

**Files:**
- Modify: `backend/framewise/faces/handlers.py` (`recluster_job`)
- Test: `backend/tests/test_recluster_lock_pg.py` (new, Postgres-gated)

- [ ] **Step 1: Write the failing Postgres test**

Create `backend/tests/test_recluster_lock_pg.py`:
```python
import os
import pytest
from sqlalchemy import text
from framewise.db.session import make_engine
from framewise.faces.handlers import RECLUSTER_LOCK_KEY

PG = os.environ.get("FRAMEWISE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not PG, reason="no FRAMEWISE_TEST_DATABASE_URL (Postgres)")


def test_recluster_advisory_lock_is_mutually_exclusive():
    """While one transaction holds the recluster advisory lock, a second
    connection cannot also acquire it (pg_try_advisory_xact_lock -> False).
    This is what serializes concurrent recluster_job runs on Postgres."""
    eng = make_engine(PG)
    c1 = eng.connect(); c2 = eng.connect()
    try:
        t1 = c1.begin()
        got1 = c1.execute(text("SELECT pg_try_advisory_xact_lock(:k)"),
                          {"k": RECLUSTER_LOCK_KEY}).scalar()
        assert got1 is True                     # first holder acquires it
        t2 = c2.begin()
        got2 = c2.execute(text("SELECT pg_try_advisory_xact_lock(:k)"),
                          {"k": RECLUSTER_LOCK_KEY}).scalar()
        assert got2 is False                    # second is locked out
        t1.rollback()                            # release
        got3 = c2.execute(text("SELECT pg_try_advisory_xact_lock(:k)"),
                          {"k": RECLUSTER_LOCK_KEY}).scalar()
        assert got3 is True                      # now available
        t2.rollback()
    finally:
        c1.close(); c2.close(); eng.dispose()
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd backend && FRAMEWISE_TEST_DATABASE_URL="postgresql+psycopg://framewise:framewise@localhost:5432/framewise_test" .venv/bin/python -m pytest -q tests/test_recluster_lock_pg.py`
Expected: FAIL with `ImportError: cannot import name 'RECLUSTER_LOCK_KEY'`.

- [ ] **Step 3: Add the lock to `recluster_job`**

In `backend/framewise/faces/handlers.py`, add a module-level constant near the top (after imports):
```python
# Stable key for the Postgres advisory lock that serializes recluster_job across
# concurrent workers (recluster + auto_merge + hero + READY-flip all assume one
# writer). Arbitrary constant; only needs to be unique among our advisory locks.
RECLUSTER_LOCK_KEY = 815432
```
Then in `recluster_job`, inside the `with Session(bind=ctx["conn"]) as s:` block, BEFORE `recluster(s)`:
```python
    with Session(bind=ctx["conn"]) as s:
        # Serialize across concurrent workers on Postgres: hold a txn-scoped
        # advisory lock for the whole recluster body (released on commit). The
        # body rebuilds global clusters and flips CLUSTERING->READY, which assume
        # a single writer. retired embedded database needs nothing (single writer already serializes).
        if s.bind.dialect.name == "postgresql":
            s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": RECLUSTER_LOCK_KEY})
        recluster(s)
        ...
```
Add `from sqlalchemy import text` to the imports inside `recluster_job` (it already imports `update` from sqlalchemy there — extend to `from sqlalchemy import text, update`).

- [ ] **Step 4: Run to verify it passes**

Run: `cd backend && FRAMEWISE_TEST_DATABASE_URL="postgresql+psycopg://framewise:framewise@localhost:5432/framewise_test" .venv/bin/python -m pytest -q tests/test_recluster_lock_pg.py -rs`
Expected: PASS (1 test, RAN not skipped).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/handlers.py backend/tests/test_recluster_lock_pg.py
git commit -m "fix(faces): serialize recluster_job via Postgres advisory lock"
```

---

## Task 4: Full suite + Postgres verification

- [ ] **Step 1: Full backend suite (retired embedded database default)**

Run: `cd backend && .venv/bin/python -m pytest tests/ -W ignore >/dev/null 2>&1; echo rc=$?`
Expected: `rc=0` (PG-only tests skip). The coalesce + lock no-op on retired embedded database; existing clustering/handler tests stay green.

- [ ] **Step 2: Postgres-backed tests active**

Run: `cd backend && FRAMEWISE_TEST_DATABASE_URL="postgresql+psycopg://framewise:framewise@localhost:5432/framewise_test" .venv/bin/python -m pytest -q -rs tests/test_recluster_lock_pg.py tests/test_queue_skiplocked_pg.py tests/test_queue_coalesce.py; echo rc=$?`
Expected: `rc=0`, the lock test RAN (not skipped).

---

## Notes for the implementer

- Do NOT add a schema migration — both fixes are runtime (advisory lock + a `SELECT` coalesce check).
- The coalesce checks only `status='queued'` (a RUNNING recluster must not block a new enqueue, or faces added after it started would never cluster).
- `pg_advisory_xact_lock` auto-releases at transaction end (`s.commit()`/rollback) — do not release it manually.
- Keep `assign_online` per-video (it touches only that video's faces; not the bug).
