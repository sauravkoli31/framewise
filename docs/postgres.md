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
