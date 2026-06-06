#!/usr/bin/env sh
set -e
# Run migrations to head before starting any process (api or worker). Idempotent.
alembic -x "url=sqlite:///${FRAMEWISE_DATA_DIR:-/data}/framewise.db" upgrade head
exec "$@"
