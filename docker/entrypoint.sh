#!/usr/bin/env sh
set -e
# Migrate the configured PostgreSQL database before starting. Idempotent.
alembic upgrade head
exec "$@"
