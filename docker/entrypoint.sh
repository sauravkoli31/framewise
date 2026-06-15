#!/usr/bin/env sh
set -e
# Migrate the configured database (FRAMEWISE_DATABASE_URL, else the data-dir
# SQLite default) to head before starting any process. Idempotent.
alembic upgrade head
exec "$@"
