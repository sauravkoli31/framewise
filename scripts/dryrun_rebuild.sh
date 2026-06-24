#!/usr/bin/env bash
# Clone-of-live dry-run: the no-data-loss safety gate for the source-rebuild feature.
#
# Clones the live Postgres DB `framewise` into a disposable clone `framewise_dryrun`,
# applies the new alembic migrations to that real production schema/data, runs the
# data-loss-critical purge (`purge_source_derived`) against the SMALLER source, then
# asserts the no-data-loss invariants and writes a full report. The live DB is NEVER
# mutated: every write/DDL/purge targets `framewise_dryrun` only.
#
# Reproducible: re-running drops + recreates the clone, re-migrates, re-purges,
# re-asserts, and (by default) drops the clone at the end.
#
# Usage:  scripts/dryrun_rebuild.sh [--keep]      (--keep leaves framewise_dryrun)
set -euo pipefail

# --- config -----------------------------------------------------------------
PG_CONTAINER="framewise-pg"
PG_USER="framewise"
PG_PW="framewise"
LIVE_DB="framewise"
CLONE_DB="framewise_dryrun"           # the ONLY db we ever mutate
CLONE_URL="postgresql+psycopg://${PG_USER}:${PG_PW}@localhost:5432/${CLONE_DB}"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="${REPO_ROOT}/backend"
REPORT="${REPO_ROOT}/.git/sdd/dryrun-report.md"

KEEP=0
[[ "${1:-}" == "--keep" ]] && KEEP=1

# Hard guard: refuse to ever name the live db as the mutation target.
if [[ "${CLONE_DB}" == "${LIVE_DB}" ]]; then
  echo "FATAL: clone db == live db; refusing to run." >&2; exit 1
fi

# In-container psql against the maintenance db (postgres) for DROP/CREATE DATABASE.
admin_sql() { docker exec "${PG_CONTAINER}" psql -U "${PG_USER}" -d postgres -tA -c "$1"; }
# In-container psql against the CLONE (read-only verification queries).
clone_sql() { docker exec "${PG_CONTAINER}" psql -U "${PG_USER}" -d "${CLONE_DB}" -tA -c "$1"; }

cleanup_clone() {
  echo "==> Cleanup: DROP DATABASE ${CLONE_DB}"
  admin_sql "DROP DATABASE IF EXISTS ${CLONE_DB}" >/dev/null || true
}

# --- 1) CLONE ---------------------------------------------------------------
echo "==> [1] Cloning ${LIVE_DB} -> ${CLONE_DB}"
admin_sql "DROP DATABASE IF EXISTS ${CLONE_DB}" >/dev/null
admin_sql "CREATE DATABASE ${CLONE_DB}" >/dev/null
docker exec "${PG_CONTAINER}" sh -c \
  "PGPASSWORD=${PG_PW} pg_dump -U ${PG_USER} ${LIVE_DB} | psql -q -U ${PG_USER} ${CLONE_DB}" >/dev/null

if [[ "${KEEP}" -eq 0 ]]; then trap cleanup_clone EXIT; fi

echo "    clone row counts:"
clone_sql "SELECT 'sources', count(*) FROM sources
           UNION ALL SELECT 'videos', count(*) FROM videos
           UNION ALL SELECT 'faces', count(*) FROM faces
           UNION ALL SELECT 'people', count(*) FROM people
           UNION ALL SELECT 'face_clusters', count(*) FROM face_clusters;"

# --- 2) MIGRATIONS ON REAL DATA --------------------------------------------
echo "==> [2] alembic upgrade head on ${CLONE_DB}"
cd "${BACKEND}"
# shellcheck disable=SC1091
. .venv/bin/activate
echo "    before: $(FRAMEWISE_DATABASE_URL="${CLONE_URL}" alembic current 2>/dev/null | tail -1)"
FRAMEWISE_DATABASE_URL="${CLONE_URL}" alembic upgrade head
echo "    after:  $(FRAMEWISE_DATABASE_URL="${CLONE_URL}" alembic current 2>/dev/null | tail -1)"

# --- 3) BASELINE + 4) PURGE + 5) ASSERT + report ---------------------------
echo "==> [3-5] baseline + purge + assert (python, ${CLONE_DB})"
FRAMEWISE_DATABASE_URL="${CLONE_URL}" REPORT_PATH="${REPORT}" \
  python "${REPO_ROOT}/scripts/_dryrun_rebuild.py"
rc=$?

echo "==> Report written to ${REPORT}"
exit $rc
