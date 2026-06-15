# Postgres Migration (dual-DB, concurrent workers) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let Framewise run its backend + workers against PostgreSQL (selected by `FRAMEWISE_DATABASE_URL`) with N concurrent workers claiming jobs safely, while keeping SQLite the zero-setup local default and the fast test backend.

**Architecture:** SQLAlchemy already abstracts the ORM/DDL; only two spots are dialect-specific — engine construction (`make_engine`: SQLite PRAGMAs vs Postgres pool) and the raw job-claim SQL (`claim_next`: add `FOR UPDATE SKIP LOCKED` on Postgres). A configurable `database_url` setting feeds the engine, the worker, diagnostics, and Alembic. The worker launcher spawns N processes with unique ids. Postgres runs as a docker-compose service; the app stays local processes. No data migration (fresh rebuild).

**Tech Stack:** Python 3.12, SQLAlchemy 2, Alembic, PostgreSQL 18, psycopg v3, pydantic-settings, pytest 9.x, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-06-16-postgres-migration-design.md`.

---

## Prerequisites (do once before starting)

- Install the Postgres driver into the backend venv: `cd backend && .venv/bin/pip install 'psycopg[binary]>=3.2'` (Task 1 also records it in `pyproject.toml`). Several engine tests construct a `postgresql+psycopg://` engine, which imports the driver at creation.
- A running Postgres for the PG-backed tests. One is already up (container `framewise-pg`, `postgresql+psycopg://framewise:framewise@localhost:5432/framewise`). Create a **separate test database** so tests never touch app data:
  `docker exec framewise-pg psql -U framewise -d framewise -c "CREATE DATABASE framewise_test;"`
  Then export for the PG-backed tests: `export FRAMEWISE_TEST_DATABASE_URL="postgresql+psycopg://framewise:framewise@localhost:5432/framewise_test"`.
  Tests that need Postgres **skip** when this env var is unset, so `make test-backend` stays SQLite-only.

**Conventions:** backend tests run from `backend/` with the venv active (`.venv/bin/python -m pytest -q tests/<file>`). pytest 9.x prints `.`/`u` progress and may omit a "N passed" line; **the exit code is authoritative** (`echo rc=$?`). Commits are plain — NO co-author / AI-attribution footer.

---

## File Structure

- `backend/pyproject.toml` (modify) — add `psycopg[binary]` dependency.
- `backend/framewise/config.py` (modify) — `database_url` setting + validator.
- `backend/framewise/db/session.py` (modify) — dialect-aware `make_engine`.
- `backend/framewise/api/deps.py`, `backend/framewise/faces/diagnostics.py` (modify) — use `settings.database_url`.
- `backend/framewise/jobs/queue.py` (modify) — `claim_next` `SKIP LOCKED` on Postgres.
- `backend/framewise/worker/__main__.py` (modify) — configurable URL, concurrency launcher, unique `worker_id`.
- `backend/framewise/alembic/env.py` (modify) — default URL from settings, dialect-conditional `render_as_batch`.
- `backend/framewise/alembic/versions/376b0c78d5cd_action_log_faces_ignored.py` (modify) — portable boolean default.
- `docker/entrypoint.sh` (modify) — migrate the configured DB.
- `docker/docker-compose.yml` (modify) — add `db` service, wire api/worker.
- `docs/postgres.md` (new) — deployment recipe.
- New tests: `tests/test_config_database_url.py`, `tests/test_db_engine.py`, `tests/test_worker_launcher.py`, `tests/test_queue_skiplocked_pg.py`, `tests/test_alembic_upgrade.py`.

---

## Task 1: psycopg dependency + `database_url` setting

**Files:**
- Modify: `backend/pyproject.toml`
- Modify: `backend/framewise/config.py`
- Test: `backend/tests/test_config_database_url.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_config_database_url.py`:
```python
from framewise.config import Settings


def test_database_url_defaults_to_sqlite_under_data_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("FRAMEWISE_DATABASE_URL", raising=False)
    s = Settings(data_dir=tmp_path)
    assert s.database_url == f"sqlite:///{tmp_path}/framewise.db"


def test_database_url_env_override_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", "postgresql+psycopg://u:p@h:5432/db")
    s = Settings(data_dir=tmp_path)
    assert s.database_url == "postgresql+psycopg://u:p@h:5432/db"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_config_database_url.py`
Expected: FAIL with `AttributeError: 'Settings' object has no attribute 'database_url'`.

- [ ] **Step 3: Add the setting**

In `backend/framewise/config.py`, add `model_validator` to the pydantic import and the field + validator:
```python
from pydantic import Field, model_validator
```
Add the field after `ml_remote_token` (inside `Settings`):
```python
    database_url: str | None = Field(default=None, validation_alias="FRAMEWISE_DATABASE_URL")

    @model_validator(mode="after")
    def _default_database_url(self) -> "Settings":
        if not self.database_url:
            self.database_url = f"sqlite:///{self.data_dir}/framewise.db"
        return self
```

- [ ] **Step 4: Record the dependency**

In `backend/pyproject.toml`, add to the `dependencies = [ ... ]` array:
```toml
  "psycopg[binary]>=3.2",
```
(The venv install was done in Prerequisites; this keeps the manifest honest.)

- [ ] **Step 5: Run test to verify it passes**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_config_database_url.py`
Expected: PASS (2 tests).

- [ ] **Step 6: Commit**

```bash
git add backend/pyproject.toml backend/framewise/config.py backend/tests/test_config_database_url.py
git commit -m "feat(config): FRAMEWISE_DATABASE_URL setting (defaults to data-dir SQLite)"
```

---

## Task 2: Dialect-aware `make_engine`

**Files:**
- Modify: `backend/framewise/db/session.py`
- Test: `backend/tests/test_db_engine.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_db_engine.py`:
```python
from sqlalchemy import text
from sqlalchemy.pool import QueuePool

from framewise.db.session import make_engine


def test_sqlite_engine_applies_pragmas(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path}/t.db")
    with eng.connect() as c:
        assert c.execute(text("PRAGMA journal_mode")).scalar().lower() == "wal"
        assert int(c.execute(text("PRAGMA busy_timeout")).scalar()) >= 5000
        assert int(c.execute(text("PRAGMA foreign_keys")).scalar()) == 1


def test_postgres_engine_uses_queuepool_and_no_sqlite_pragmas():
    # Engine creation is lazy (no connection), so this needs no running Postgres;
    # it only needs the psycopg driver importable.
    eng = make_engine("postgresql+psycopg://u:p@localhost:5432/db")
    assert eng.dialect.name == "postgresql"
    assert isinstance(eng.pool, QueuePool)
    assert eng.pool.pre_ping is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_db_engine.py`
Expected: FAIL — `test_postgres_engine_*` fails because the current `make_engine` always passes `connect_args={"check_same_thread": False}` (a SQLite-only arg) and registers the PRAGMA `connect` listener, and uses the default pool, not `QueuePool` with `pre_ping`.

- [ ] **Step 3: Rewrite `make_engine`**

Replace the body of `backend/framewise/db/session.py` (keep `_apply_pragmas` as-is) with:
```python
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool


def _apply_pragmas(dbapi_conn, read_only: bool) -> None:
    cur = dbapi_conn.cursor()
    try:
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        if read_only:
            cur.execute("PRAGMA query_only=ON")
    finally:
        cur.close()


def make_engine(url: str, *, read_only: bool = False) -> Engine:
    backend = make_url(url).get_backend_name()

    if backend == "sqlite":
        eng = create_engine(url, future=True,
                            connect_args={"check_same_thread": False})

        @event.listens_for(eng, "connect")
        def _on_connect(dbapi_conn, _record):  # noqa: ANN001
            _apply_pragmas(dbapi_conn, read_only)

        return eng

    # PostgreSQL (and any other server DB): connection pool, no SQLite PRAGMAs.
    # `read_only` is SQLite-only (query_only PRAGMA); server DBs need no such flag
    # here — the only read_only caller (diagnostics) issues SELECTs exclusively.
    return create_engine(
        url, future=True, poolclass=QueuePool,
        pool_size=5, max_overflow=5, pool_pre_ping=True, pool_recycle=1800,
    )


def make_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, future=True, expire_on_commit=False)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_db_engine.py`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/db/session.py backend/tests/test_db_engine.py
git commit -m "feat(db): dialect-aware make_engine (SQLite PRAGMAs vs Postgres pool)"
```

---

## Task 3: Route call sites to `settings.database_url`

**Files:**
- Modify: `backend/framewise/api/deps.py:16`
- Modify: `backend/framewise/faces/diagnostics.py:154`
- Test: existing suite (regression guard)

- [ ] **Step 1: Baseline — confirm related tests pass**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_api_health.py tests/test_faces_diagnostics.py`
Expected: PASS (if `test_faces_diagnostics.py` doesn't exist, run `tests/test_api_health.py` alone). If a baseline test fails, STOP and report BLOCKED.

- [ ] **Step 2: Update `api/deps.py`**

In `backend/framewise/api/deps.py`, change:
```python
    return make_engine(f"sqlite:///{s.data_dir}/framewise.db")
```
to:
```python
    return make_engine(s.database_url)
```

- [ ] **Step 3: Update `faces/diagnostics.py`**

In `backend/framewise/faces/diagnostics.py:154`, change:
```python
    eng = make_engine(f"sqlite:///{s.data_dir}/framewise.db", read_only=True)
```
to:
```python
    eng = make_engine(s.database_url, read_only=True)
```

- [ ] **Step 4: Run regression**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_api_health.py tests/test_api_artifacts.py`
Expected: PASS — default `database_url` is the same SQLite path as before, so behavior is unchanged.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/api/deps.py backend/framewise/faces/diagnostics.py
git commit -m "refactor(db): build engines from settings.database_url"
```

---

## Task 4: `claim_next` concurrent-safe on Postgres (`SKIP LOCKED`)

**Files:**
- Modify: `backend/framewise/jobs/queue.py:35-43`
- Test: `backend/tests/test_queue_skiplocked_pg.py` (new) + existing `tests/test_queue.py` (SQLite regression)

- [ ] **Step 1: Baseline — confirm SQLite queue tests pass**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_queue.py tests/test_queue_exclude_release.py`
Expected: PASS.

- [ ] **Step 2: Write the failing Postgres concurrency test**

Create `backend/tests/test_queue_skiplocked_pg.py`:
```python
import os
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base
from framewise.jobs import queue as q
from framewise.contracts.enums import JobType

PG = os.environ.get("FRAMEWISE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not PG, reason="no FRAMEWISE_TEST_DATABASE_URL (Postgres)")


@pytest.fixture()
def pg_engine():
    eng = make_engine(PG)
    # clean slate for this test's tables
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


def test_concurrent_claims_are_disjoint_under_skip_locked(pg_engine):
    # enqueue 50 NOOP jobs
    Session = make_session_factory(pg_engine)
    with Session() as s:
        for _ in range(50):
            q.enqueue(s, JobType.NOOP, {})
        s.commit()

    def drain(worker_id):
        claimed = []
        with pg_engine.connect() as conn:
            while True:
                job = q.claim_next(conn, worker_id=worker_id, lease_seconds=600)
                if job is None:
                    break
                claimed.append(job["id"])
        return claimed

    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(drain, [f"w{i}" for i in range(4)]))

    all_ids = [i for r in results for i in r]
    assert sorted(all_ids) == list(range(1, 51))      # every job claimed once
    assert len(all_ids) == len(set(all_ids))           # no double-claim
```
(Uses `JobType.NOOP` with an empty `{}` payload — the no-op job type, exactly as `tests/test_queue.py` already does.)

- [ ] **Step 3: Run to verify it fails**

Run (with Postgres available): `cd backend && FRAMEWISE_TEST_DATABASE_URL="postgresql+psycopg://framewise:framewise@localhost:5432/framewise_test" .venv/bin/python -m pytest -q tests/test_queue_skiplocked_pg.py`
Expected: Without `SKIP LOCKED`, concurrent claimers race on the same `SELECT ... LIMIT 1` row and either double-claim or deadlock/serialize — the disjoint/exactly-once assertion fails (or it errors). If `FRAMEWISE_TEST_DATABASE_URL` is unset, the test SKIPS (acceptable locally, but you must run it against PG before the task is done).

- [ ] **Step 4: Add the dialect branch**

In `backend/framewise/jobs/queue.py`, inside `claim_next`, just before the `row = conn.execute(...)` call, compute the locking clause, and add it after `LIMIT 1` in the subquery:
```python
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
```
(Postgres places the locking clause after `LIMIT`; SQLite gets the empty string, so its query is byte-identical to today's.)

- [ ] **Step 5: Run both the PG test and the SQLite regression**

Run: `cd backend && FRAMEWISE_TEST_DATABASE_URL="postgresql+psycopg://framewise:framewise@localhost:5432/framewise_test" .venv/bin/python -m pytest -q tests/test_queue_skiplocked_pg.py tests/test_queue.py tests/test_queue_exclude_release.py`
Expected: PASS — exactly-once concurrent claiming on Postgres; SQLite queue behavior unchanged.

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/jobs/queue.py backend/tests/test_queue_skiplocked_pg.py
git commit -m "feat(jobs): claim_next uses FOR UPDATE SKIP LOCKED on Postgres"
```

---

## Task 5: Worker launcher — configurable URL, concurrency, unique ids

**Files:**
- Modify: `backend/framewise/worker/__main__.py`
- Test: `backend/tests/test_worker_launcher.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_worker_launcher.py`:
```python
import os
import socket

from framewise.worker import __main__ as m


def test_worker_id_has_host_and_pid():
    wid = m._worker_id()
    assert socket.gethostname() in wid
    assert str(os.getpid()) in wid


def test_single_worker_runs_in_process(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_WORKER_CONCURRENCY", "1")
    calls = []
    monkeypatch.setattr(m, "_run_one", lambda: calls.append("run"))
    m.main()
    assert calls == ["run"]


def test_multi_worker_spawns_n_processes(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_WORKER_CONCURRENCY", "3")
    procs = []

    class FakeProc:
        def __init__(self, target):
            self.target = target
            procs.append(self)
        def start(self): self.started = True
        def join(self): self.joined = True
        def terminate(self): self.terminated = True

    monkeypatch.setattr(m, "Process", FakeProc)
    monkeypatch.setattr(m, "_run_one", lambda: None)
    monkeypatch.setattr(m.signal, "signal", lambda *a, **k: None)
    m.main()
    assert len(procs) == 3
    assert all(p.started and p.joined for p in procs)
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_worker_launcher.py`
Expected: FAIL with `AttributeError` (`_worker_id`, `_run_one`, `Process` not in module).

- [ ] **Step 3: Rewrite `worker/__main__.py`**

Replace `backend/framewise/worker/__main__.py` with:
```python
import os
import signal
import socket
from multiprocessing import Process

from framewise.config import get_settings
from framewise.db.session import make_engine
from framewise.worker.loop import run_forever
from framewise.worker import handlers  # noqa: F401 (registers NOOP handler)
from framewise.media import handlers as media_handlers  # noqa: F401 (media pipeline)
from framewise.faces import handlers as faces_handlers  # noqa: F401 (DETECT_FACES)


def _worker_id() -> str:
    # Unique per process so concurrent workers never share a lease/orphan id.
    return f"worker-{socket.gethostname()}-{os.getpid()}"


def _run_one() -> None:
    # Build the engine INSIDE the process (post-spawn): connections must never be
    # inherited across a fork/spawn boundary.
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    run_forever(make_engine(s.database_url), worker_id=_worker_id())


def main() -> None:
    n = max(1, int(os.environ.get("FRAMEWISE_WORKER_CONCURRENCY", "1")))
    if n == 1:
        _run_one()
        return
    procs = [Process(target=_run_one) for _ in range(n)]
    for p in procs:
        p.start()

    def _terminate(*_):  # noqa: ANN001
        for p in procs:
            p.terminate()

    signal.signal(signal.SIGINT, _terminate)
    signal.signal(signal.SIGTERM, _terminate)
    for p in procs:
        p.join()


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_worker_launcher.py`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/worker/__main__.py backend/tests/test_worker_launcher.py
git commit -m "feat(worker): configurable DB URL + FRAMEWISE_WORKER_CONCURRENCY + unique worker ids"
```

---

## Task 6: Alembic portability + migrate the configured DB

**Files:**
- Modify: `backend/framewise/alembic/env.py`
- Modify: `backend/framewise/alembic/versions/376b0c78d5cd_action_log_faces_ignored.py`
- Modify: `docker/entrypoint.sh`
- Test: `backend/tests/test_alembic_upgrade.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_alembic_upgrade.py`:
```python
import os
from pathlib import Path

import pytest
from alembic.config import Config
from alembic import command
from sqlalchemy import create_engine, inspect

BACKEND = Path(__file__).resolve().parents[1]


def _alembic_cfg() -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "framewise" / "alembic"))
    return cfg


def test_upgrade_head_sqlite(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path}/t.db"
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", url)   # env.py reads this via settings
    command.upgrade(_alembic_cfg(), "head")
    insp = inspect(create_engine(url))
    assert "faces" in insp.get_table_names() and "jobs" in insp.get_table_names()


@pytest.mark.skipif(not os.environ.get("FRAMEWISE_TEST_DATABASE_URL"),
                    reason="no Postgres test URL")
def test_upgrade_head_postgres(monkeypatch):
    url = os.environ["FRAMEWISE_TEST_DATABASE_URL"]
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", url)
    from framewise.db.models import Base
    eng = create_engine(url)
    Base.metadata.drop_all(eng)   # clean schema first
    eng.dispose()
    command.upgrade(_alembic_cfg(), "head")
    insp = inspect(create_engine(url))
    assert "faces" in insp.get_table_names() and "jobs" in insp.get_table_names()
```
(The test injects the URL via `FRAMEWISE_DATABASE_URL`, which `env.py` resolves through settings — no `-x`/`cmd_opts` plumbing needed.)

- [ ] **Step 2: Run to verify it fails**

Run: `cd backend && FRAMEWISE_TEST_DATABASE_URL="postgresql+psycopg://framewise:framewise@localhost:5432/framewise_test" .venv/bin/python -m pytest -q tests/test_alembic_upgrade.py`
Expected: `test_upgrade_head_postgres` FAILS — `migration 376b0c78d5cd` does `server_default=sa.text("0")` on the boolean `faces.ignored`, which Postgres rejects (`default expression is of type integer`). (`test_upgrade_head_sqlite` passes.)

- [ ] **Step 3: Make `env.py` dialect-aware and settings-aware**

Replace `backend/framewise/alembic/env.py` with:
```python
from logging.config import fileConfig
from alembic import context
from sqlalchemy import engine_from_config, pool
from framewise.db.models import Base
from framewise.config import get_settings

config = context.config

# URL precedence: `-x url=...` (tests/CLI override) > FRAMEWISE_DATABASE_URL
# (settings, else data-dir SQLite). We ALWAYS override alembic.ini's hardcoded
# sqlalchemy.url so `alembic upgrade head` migrates the configured database.
x = context.get_x_argument(as_dictionary=True)
if "url" in x:
    config.set_main_option("sqlalchemy.url", x["url"])
else:
    config.set_main_option("sqlalchemy.url", get_settings().database_url)

if config.config_file_name:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def _is_sqlite(url: str | None) -> bool:
    return bool(url) and url.startswith("sqlite")


def run_migrations_offline():
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata,
                      render_as_batch=_is_sqlite(url), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(config.get_section(config.config_ini_section),
                                     prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          render_as_batch=connection.dialect.name == "sqlite")
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
```

- [ ] **Step 4: Fix the boolean default for Postgres portability**

In `backend/framewise/alembic/versions/376b0c78d5cd_action_log_faces_ignored.py`, change the `ignored` column add from:
```python
        batch_op.add_column(sa.Column('ignored', sa.Boolean(), nullable=False, server_default=sa.text("0")))
```
to:
```python
        batch_op.add_column(sa.Column('ignored', sa.Boolean(), nullable=False, server_default=sa.false()))
```
Then audit the other migrations for the same pattern:
```bash
grep -rn "server_default=sa.text(\"[01]\")" backend/framewise/alembic/versions/
```
For every Boolean column found, replace `sa.text("0")`→`sa.false()` and `sa.text("1")`→`sa.true()`. (Integer/other columns keep their `sa.text(...)` defaults — only Boolean columns break on Postgres.)

- [ ] **Step 5: Update the docker entrypoint to migrate the configured DB**

Replace `docker/entrypoint.sh` with:
```sh
#!/usr/bin/env sh
set -e
# Migrate the configured database (FRAMEWISE_DATABASE_URL, else the data-dir
# SQLite default) to head before starting any process. Idempotent.
alembic upgrade head
exec "$@"
```
(`env.py` now resolves the URL from `FRAMEWISE_DATABASE_URL` via settings when no `-x url` is given, so the entrypoint no longer hardcodes SQLite.)

- [ ] **Step 6: Run to verify it passes**

Run: `cd backend && FRAMEWISE_TEST_DATABASE_URL="postgresql+psycopg://framewise:framewise@localhost:5432/framewise_test" .venv/bin/python -m pytest -q tests/test_alembic_upgrade.py`
Expected: PASS (both SQLite and Postgres `upgrade head` build the schema).

- [ ] **Step 7: Commit**

```bash
git add backend/framewise/alembic/env.py backend/framewise/alembic/versions/376b0c78d5cd_action_log_faces_ignored.py docker/entrypoint.sh backend/tests/test_alembic_upgrade.py
git commit -m "fix(alembic): Postgres-portable migrations (conditional batch, boolean defaults, settings URL)"
```

---

## Task 7: docker-compose Postgres service

**Files:**
- Modify: `docker/docker-compose.yml`

- [ ] **Step 1: Add the `db` service and wire api/worker**

In `docker/docker-compose.yml`, add a `db` service (before `api`), point `api` and `worker` at it, and add the volume. Add under `services:`:
```yaml
  db:
    image: postgres:18
    environment:
      POSTGRES_DB: framewise
      POSTGRES_USER: framewise
      POSTGRES_PASSWORD: framewise
    ports:
      - "127.0.0.1:5432:5432"
    volumes:
      # Postgres 18+ stores data in a major-version subdir; mount the PARENT
      # (/var/lib/postgresql), NOT /var/lib/postgresql/data, or it refuses to start.
      - framewise-pgdata:/var/lib/postgresql
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U framewise -d framewise"]
      interval: 5s
      timeout: 5s
      retries: 10
```
In BOTH the `api` and `worker` services, add to their `environment:` block:
```yaml
      FRAMEWISE_DATABASE_URL: postgresql+psycopg://framewise:framewise@db:5432/framewise
```
and add a dependency so they wait for a healthy DB (add to each service):
```yaml
    depends_on:
      db:
        condition: service_healthy
```
Then add to the `volumes:` block at the bottom:
```yaml
  framewise-pgdata: {}
```

- [ ] **Step 2: Validate compose config**

Run: `docker compose -f docker/docker-compose.yml config >/dev/null && echo "compose OK"`
Expected: `compose OK` (no schema errors).

- [ ] **Step 3: Commit**

```bash
git add docker/docker-compose.yml
git commit -m "feat(docker): Postgres db service + wire api/worker to it"
```

---

## Task 8: Deployment recipe doc

**Files:**
- Create: `docs/postgres.md`

- [ ] **Step 1: Write the doc**

Create `docs/postgres.md`:
```markdown
# Running Framewise on PostgreSQL

SQLite stays the zero-setup default. To run the real deployment on Postgres
(robust under heavy operations, supports concurrent workers):

## 1. Start Postgres

    docker compose -f docker/docker-compose.yml up -d db
    # or a standalone container:
    # docker run -d --name framewise-pg -e POSTGRES_DB=framewise \
    #   -e POSTGRES_USER=framewise -e POSTGRES_PASSWORD=framewise \
    #   -p 5432:5432 -v framewise-pgdata:/var/lib/postgresql postgres:18

## 2. Point the app at it + migrate

    export FRAMEWISE_DATABASE_URL="postgresql+psycopg://framewise:framewise@localhost:5432/framewise"
    cd backend && .venv/bin/alembic upgrade head

## 3. Run backend + concurrent workers

    # backend (same shell / same env)
    .venv/bin/python -m uvicorn framewise.api.app:create_app --factory --host 127.0.0.1 --port 8010

    # worker(s) — run N in parallel
    FRAMEWISE_WORKER_CONCURRENCY=4 .venv/bin/python -m framewise.worker

`FRAMEWISE_WORKER_CONCURRENCY` defaults to 1 (back-compatible). On this Mac
(12 cores), 4 is a good starting point — `sample_frames` is local-CPU-bound.

To go back to SQLite, unset `FRAMEWISE_DATABASE_URL`.
```

- [ ] **Step 2: Commit**

```bash
git add docs/postgres.md
git commit -m "docs: PostgreSQL deployment recipe"
```

---

## Task 9: Full suite green + Postgres integration verification

**Files:** none (verification only)

- [ ] **Step 1: Full backend suite on SQLite (default)**

Run: `cd backend && .venv/bin/python -m pytest tests/ -W ignore >/dev/null 2>&1; echo rc=$?`
Expected: `rc=0`. The default DB is still SQLite, so the whole suite is unaffected; the PG-only tests skip.

- [ ] **Step 2: Re-run the suite with Postgres available (PG tests active)**

Run:
```bash
cd backend && FRAMEWISE_TEST_DATABASE_URL="postgresql+psycopg://framewise:framewise@localhost:5432/framewise_test" \
  .venv/bin/python -m pytest -q tests/test_queue_skiplocked_pg.py tests/test_alembic_upgrade.py tests/test_db_engine.py; echo rc=$?
```
Expected: `rc=0` — the `SKIP LOCKED` concurrency test and the Postgres `upgrade head` both pass against the live container.

- [ ] **Step 3: End-to-end smoke against Postgres (manual, optional)**

```bash
# fresh schema on the app DB
export FRAMEWISE_DATABASE_URL="postgresql+psycopg://framewise:framewise@localhost:5432/framewise"
cd backend && .venv/bin/alembic upgrade head
# start backend + a worker pool pointing at PG, hit /healthz and /api/system/hardware
```
Expected: backend boots against Postgres, `/healthz` 200; enqueued jobs are claimed by workers. (This is the live cutover — do it when ready to rebuild the library.)

- [ ] **Step 4: Commit (only if Steps 1-2 required a fix)** — otherwise skip.
```

---

## Notes for the implementer

- **Postgres `LIMIT … FOR UPDATE SKIP LOCKED` order:** the locking clause comes *after* `LIMIT 1` (Task 4). SQLite gets an empty locking string, so its statement is unchanged.
- **multiprocessing on macOS** uses the `spawn` start method: each child re-imports `framewise.worker.__main__` (re-running the top-level handler-registration imports) and runs `_run_one`, which builds its own engine. Never share an engine/connection across the spawn boundary.
- **Don't** convert JSON `Text` columns to `JSONB`, migrate existing data, or dockerize the backend/worker — all out of scope per the spec.
- **psycopg v3** uses the `postgresql+psycopg://` URL scheme (not `postgresql+psycopg2://`).
