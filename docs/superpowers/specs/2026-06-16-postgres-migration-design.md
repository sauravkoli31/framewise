# Postgres Migration (dual-DB, concurrent workers) — Design

**Date:** 2026-06-16
**Status:** Approved (brainstorming) → ready for implementation plan
**Owner:** Framewise

## Problem

Two production failures on the live 272-video / 160k-face library were both **SQLite limitations**, not application bugs:

1. **`too many SQL variables`** — the source rebuild/delete (`purge_source`) overflowed SQLite's `SQLITE_MAX_VARIABLE_NUMBER`. (Already fixed DB-agnostically by switching a large `IN (list)` to a subquery — commit `d48a15c` — but the class of limit is SQLite-specific.)
2. **`database is locked`** — SQLite's single-writer model: the long rebuild write transaction held the one write lock past `busy_timeout=5000`, so a worker's job-claim couldn't acquire it and the worker process crashed.

The goal is to run the real deployment on **PostgreSQL** to (a) eliminate these limits and (b) enable **multiple concurrent workers** (SQLite's single writer prevents real worker parallelism; Postgres MVCC + `FOR UPDATE SKIP LOCKED` enables it).

## Goals

1. Run the backend + workers against PostgreSQL, selected by configuration.
2. Eliminate SQLite's variable cap and write-lock contention in production.
3. Allow N concurrent worker processes claiming jobs safely (no double-claim, no lock crashes).
4. Keep SQLite as the **zero-setup local default and the fast test backend** (Framewise is local-first; the 380-test suite runs on file/in-memory SQLite).

## Non-goals (out of scope)

- **Data migration.** The owner will rebuild the library fresh on Postgres (also needed for benchmarking other changes). No SQLite→Postgres copy tool.
- Converting JSON-in-`Text` columns to native `JSONB` (payloads are parsed in Python; portable as-is).
- Dockerizing the backend/worker themselves (they stay local processes; only Postgres is containerized).
- Replacing SQLite everywhere (dual-support is intentional).

## Decisions

- **Postgres 18**, driver **psycopg v3** (`postgresql+psycopg://`).
- **Dual-DB:** `FRAMEWISE_DATABASE_URL` selects the backend; default stays SQLite.
- **Worker concurrency** default `1` (backward-compatible); recommended `~4` for the live Mac (12 cores; `sample_frames` is local-CPU-bound so a few workers help).
- Postgres runs as a **docker-compose service**; the local backend/worker connect to `localhost:5432`. The remote-ML SSH-tunnel stack is unaffected.

## Design

### 1. Configuration & engine (dialect-aware)

- Add `database_url: str | None = None` to `Settings` (env `FRAMEWISE_DATABASE_URL`); a `model_validator(mode="after")` fills it with `f"sqlite:///{data_dir}/framewise.db"` when unset — so the env var always wins and the SQLite default stays data-dir-relative.
- The three hardcoded `sqlite:///{data_dir}/framewise.db` call sites — `api/deps.py`, `worker/__main__.py`, `faces/diagnostics.py` — read `settings.database_url` instead. (`diagnostics.py` keeps `read_only=True`.)
- `make_engine(url, *, read_only=False)` becomes dialect-aware via the URL:
  - **SQLite:** keep the current `connect`-time PRAGMAs (WAL, busy_timeout, synchronous, foreign_keys, query_only) and `check_same_thread=False`.
  - **PostgreSQL:** no SQLite PRAGMAs. Use `QueuePool` with `pool_size` (default 5), `max_overflow` (default 5), `pool_pre_ping=True`, `pool_recycle=1800`. `read_only` is a no-op on Postgres — it only maps to SQLite's `query_only` PRAGMA; `diagnostics.py` (the sole `read_only=True` caller) issues SELECTs exclusively, so no PG-side enforcement is needed.
  - Branch on `make_url(url).get_backend_name()`.

### 2. Concurrent-safe job queue (`claim_next`)

`jobs/queue.py:claim_next` branches on `conn.dialect.name`:

- **PostgreSQL:**
  ```sql
  UPDATE jobs SET status='running', worker_id=:w, lease_until=:lu,
                  lease_epoch=lease_epoch+1, attempts=attempts+1, started_at=:t
  WHERE id = (
    SELECT id FROM jobs
    WHERE status='queued' AND attempts < max_attempts {AND type NOT IN (:excl...)}
    ORDER BY priority, id
    FOR UPDATE SKIP LOCKED
    LIMIT 1)
  RETURNING id, type, payload, attempts, lease_epoch
  ```
  `SKIP LOCKED` lets concurrent workers grab disjoint rows without blocking or double-claiming.
- **SQLite:** keep today's query verbatim (single writer makes the subquery race-free).

Both paths return the same `RETURNING` columns, so `complete`/`fail`/`release`/`reclaim_orphans` and the worker loop are unchanged. The `exclude_types` parameter expansion is preserved in both.

### 3. Worker concurrency

- **Unique `worker_id` per process:** `f"worker-{socket.gethostname()}-{os.getpid()}"` (today's hostname-only id collides across processes — breaks lease/orphan tracking). `reclaim_orphans` is already lease-expiry-based, so distinct ids reclaim each other's *expired* jobs correctly.
- **Launcher:** `python -m framewise.worker` reads `FRAMEWISE_WORKER_CONCURRENCY` (int, default 1). For `1` it runs `run_forever` in-process (today's behavior). For `N>1` it spawns N child processes (`multiprocessing`), each building its **own** engine (no cross-process connection sharing) and a unique `worker_id`, each running `run_forever`; the parent waits and propagates termination (SIGINT/SIGTERM → terminate children).
- No change to `run_once`/`worker_tick`/`run_forever` logic.

### 4. Postgres deployment

- Add a `db` service to `docker-compose.yml`: `image: postgres:18`, env `POSTGRES_DB=framewise`/`POSTGRES_USER`/`POSTGRES_PASSWORD`, a named volume mounted at **`/var/lib/postgresql`** (Postgres 18+ stores data in a major-version subdirectory there — mounting the old `/var/lib/postgresql/data` path makes the container refuse to start), a `pg_isready` healthcheck, port `5432:5432`.
- Add `psycopg[binary]` (v3) to backend dependencies (`pyproject.toml`).
- Live-instance recipe: `docker compose up -d db`, then run backend/worker with `FRAMEWISE_DATABASE_URL=postgresql+psycopg://framewise:…@localhost:5432/framewise` and `FRAMEWISE_WORKER_CONCURRENCY=4`. Alembic `upgrade head` runs against PG on startup (existing startup migration path), creating the schema fresh.
- Document the recipe in `docs/` (deployment/hardware doc or a new `docs/postgres.md`).

### 5. Alembic portability

The migrations must run cleanly on Postgres (fresh `upgrade head`). Concrete fixes found in the audit:

- **`env.py`:** `render_as_batch=True` is set unconditionally — it's a SQLite ALTER workaround. Make it `render_as_batch = connection.dialect.name == "sqlite"` (both offline/online config blocks).
- **Boolean `server_default`:** `376b0c78d5cd` adds `faces.ignored` with `server_default=sa.text("0")`. On Postgres a `boolean` column rejects `DEFAULT 0` (integer). Replace integer-literal boolean defaults with the portable `sa.false()` / `sa.true()` (renders `0` on SQLite, `false`/`true` on PG). Audit **all** migrations for `server_default=sa.text("0"|"1")` on Boolean columns and fix each.
- `op.batch_alter_table(...)` blocks are safe: for non-SQLite dialects alembic emits direct `ALTER` (recreate is SQLite-only). `op.create_table` and standard column types port cleanly.

### 6. Testing

- The suite stays on **SQLite** (fast, no container) — unchanged fixtures.
- Add a **Postgres-backed integration test** for `claim_next` `SKIP LOCKED`: enqueue K jobs, run 2 concurrent claimers (threads/processes), assert each job is claimed exactly once (disjoint, no duplicates) and no deadlock. **Skipped** unless `FRAMEWISE_TEST_DATABASE_URL` is set (CI/manual provides a Postgres). Local `make test-backend` stays SQLite-only and green.
- Add a unit test that `make_engine` applies SQLite PRAGMAs only for SQLite URLs and pool args only for Postgres URLs (assert via engine inspection / a mocked connect), no real PG needed.
- Add a test that the worker launcher computes unique `worker_id`s and honors `FRAMEWISE_WORKER_CONCURRENCY` (mock `multiprocessing`/`run_forever`; assert N spawns with distinct ids).
- Run `alembic upgrade head` against both a temp SQLite file and (when `FRAMEWISE_TEST_DATABASE_URL` is set) Postgres in a test, asserting it succeeds.

### 7. Unchanged

Models (`LargeBinary` embeddings → `bytea`, `Text` JSON → `text`, `Integer` PK → `IDENTITY`/`SERIAL` — all via SQLAlchemy), embedding `pack/unpack`, all job handlers, `purge_source` (already subquery-based), the remote-ML inference stack + SSH tunnel, and the frontend.

## Risks & mitigations

- **`claim_next` dialect drift** — two SQL strings to keep in sync. Mitigation: shared parameter binding + the Postgres concurrent-claim integration test; identical `RETURNING` contract.
- **Migration fails on PG despite audit** — a missed dialect-specific default/DDL. Mitigation: the `alembic upgrade head` test against Postgres is the gate; run it before declaring done.
- **Connection exhaustion** — N workers × pool + API pool vs PG `max_connections` (default 100). Mitigation: modest `pool_size`/`max_overflow` defaults; N≈4 keeps total well under 100.
- **`multiprocessing` start method** — macOS default `spawn` re-imports; ensure each child builds its own engine after fork/spawn (no inherited connections). Mitigation: build engine inside the child entrypoint, not the parent.
- **Worker `worker_id` change** interacts with in-flight SQLite leases — irrelevant here (fresh PG DB; SQLite path keeps working with the new per-pid id, which only improves correctness).
