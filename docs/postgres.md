# PostgreSQL and pgvector

PostgreSQL 17 is Framewise's only database. The `vector` extension stores face
embeddings and powers bounded HNSW candidate retrieval; `pg_trgm` accelerates
filename and person-name searches. Startup rejects missing extensions or a
schema revision other than the application head.

## 1. Start Postgres

    docker compose -f docker/docker-compose.yml up -d db
    # or a standalone container using pgvector/pgvector:pg17

## 2. Point the app at it + migrate

    export FRAMEWISE_DATABASE_URL="postgresql+psycopg://framewise:change-me@localhost:5432/framewise"
    cd backend && .venv/bin/alembic upgrade head

## 3. Run backend + concurrent workers

    # backend (same shell / same env)
    .venv/bin/python -m uvicorn framewise.api.app:create_app --factory --host 127.0.0.1 --port 8010

    # worker(s) — run N in parallel
    FRAMEWISE_WORKER_CONCURRENCY=4 .venv/bin/python -m framewise.worker

`FRAMEWISE_WORKER_CONCURRENCY` defaults to 1. Four workers is a reasonable
starting point on a 12-core host; monitor database connections, CPU, and I/O.

## Required extensions

The baseline migration runs `CREATE EXTENSION IF NOT EXISTS vector` and
`CREATE EXTENSION IF NOT EXISTS pg_trgm`. The database role running migrations
must be allowed to install them. Runtime roles only need normal application
schema privileges.

## Reference-search tuning

`FRAMEWISE_REFERENCE_CANDIDATE_LIMIT` defaults to `50000`. pgvector HNSW
retrieves at most that many eligible face candidates; existing NumPy code then
recomputes exact cosine scores before folding and ranking video results.

## Backup

Back up both PostgreSQL and the artifact directory. Use `pg_dump -Fc framewise`
for logical database backups, and copy the configured `FRAMEWISE_DATA_DIR` with
the services stopped or using a filesystem snapshot. Restore both from the same
backup point so database artifact references remain consistent.
