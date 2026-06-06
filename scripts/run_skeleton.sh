#!/usr/bin/env bash
# Walking-skeleton end-to-end orchestration script.
# Starts the worker + API, runs Playwright, then tears everything down.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
export FRAMEWISE_DATA_DIR="$REPO/data"

echo "==> FRAMEWISE_DATA_DIR=$FRAMEWISE_DATA_DIR"

# ── 1. Build the SPA ──────────────────────────────────────────────────────────
echo "==> Building SPA..."
(cd "$REPO/frontend" && npm run build)

# ── 2. Prepare the data directory and schema ──────────────────────────────────
mkdir -p "$FRAMEWISE_DATA_DIR"

echo "==> Running alembic migrations..."
(
  cd "$REPO/backend"
  # shellcheck disable=SC1091
  . .venv/bin/activate
  FRAMEWISE_DATA_DIR="$FRAMEWISE_DATA_DIR" \
    alembic -x "url=sqlite:///$FRAMEWISE_DATA_DIR/framewise.db" upgrade head
)

# ── 3. Start the worker ───────────────────────────────────────────────────────
echo "==> Starting worker..."
(
  cd "$REPO/backend"
  # shellcheck disable=SC1091
  . .venv/bin/activate
  # exec so the captured $! is the worker process itself (not the subshell),
  # otherwise cleanup kills the subshell and orphans the worker.
  FRAMEWISE_DATA_DIR="$FRAMEWISE_DATA_DIR" \
    exec python -m framewise.worker
) &
WORKER_PID=$!

# ── 4. Start the API server ───────────────────────────────────────────────────
echo "==> Starting API server..."
(
  cd "$REPO/backend"
  # shellcheck disable=SC1091
  . .venv/bin/activate
  # exec so the captured $! is uvicorn itself (not the subshell), so cleanup
  # actually frees port 8000 instead of orphaning the server.
  FRAMEWISE_DATA_DIR="$FRAMEWISE_DATA_DIR" \
    exec uvicorn framewise.api.app:create_app \
      --factory --host 127.0.0.1 --port 8000
) &
API_PID=$!

cleanup() {
  echo "==> Cleaning up PIDs: worker=$WORKER_PID api=$API_PID"
  kill "$WORKER_PID" 2>/dev/null || true
  kill "$API_PID"    2>/dev/null || true
  wait "$WORKER_PID" 2>/dev/null || true
  wait "$API_PID"    2>/dev/null || true
}
trap cleanup EXIT

# ── 5. Wait for the API to be ready ──────────────────────────────────────────
echo "==> Waiting for API health check..."
ELAPSED=0
until curl -sf -H "Host: 127.0.0.1" "http://127.0.0.1:8000/api/health" > /dev/null 2>&1; do
  if [ "$ELAPSED" -ge 20 ]; then
    echo "ERROR: API did not come up within 20 seconds." >&2
    exit 1
  fi
  sleep 1
  ELAPSED=$((ELAPSED + 1))
done
echo "==> API is up."

# ── 6. Run Playwright ─────────────────────────────────────────────────────────
# Only the skeleton smoke here (empty DB). The golden-path spec needs a seeded
# library and runs via `make golden` (scripts/run_golden_path.sh).
echo "==> Running Playwright tests..."
set +e
(cd "$REPO/frontend" && npx playwright test skeleton)
PLAYWRIGHT_EXIT=$?
set -e

echo "==> Playwright exited with code $PLAYWRIGHT_EXIT"
exit $PLAYWRIGHT_EXIT
