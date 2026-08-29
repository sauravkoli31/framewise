#!/usr/bin/env bash
# Walking-skeleton end-to-end orchestration script.
# Starts the worker + API, runs Playwright, then tears everything down.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
: "${FRAMEWISE_E2E_DATABASE_URL:?Set this to a dedicated PostgreSQL test database URL}"
export FRAMEWISE_DATABASE_URL="$FRAMEWISE_E2E_DATABASE_URL"
export FRAMEWISE_DATA_DIR="$REPO/data"

# A free ephemeral port — NEVER a fixed one. A fixed port (e.g. 8000) silently
# collides with a live dev instance: our uvicorn fails to bind, the health
# check is answered by the LIVE server, and Playwright drives real user data.
E2E_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
export E2E_BASE_URL="http://127.0.0.1:$E2E_PORT"

echo "==> FRAMEWISE_DATA_DIR=$FRAMEWISE_DATA_DIR"
echo "==> E2E_BASE_URL=$E2E_BASE_URL"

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
  FRAMEWISE_DATA_DIR="$FRAMEWISE_DATA_DIR" alembic upgrade head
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
  # actually frees the port instead of orphaning the server.
  FRAMEWISE_DATA_DIR="$FRAMEWISE_DATA_DIR" \
  FRAMEWISE_ALLOWED_ORIGINS="http://127.0.0.1:$E2E_PORT,http://localhost:$E2E_PORT" \
    exec uvicorn framewise.api.app:create_app \
      --factory --host 127.0.0.1 --port "$E2E_PORT"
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
until curl -sf -H "Host: 127.0.0.1" "$E2E_BASE_URL/api/health" > /dev/null 2>&1; do
  if ! kill -0 "$API_PID" 2>/dev/null; then
    echo "ERROR: our API process died (port bind failure?)." >&2
    exit 1
  fi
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
