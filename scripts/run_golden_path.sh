#!/usr/bin/env bash
# Golden-path e2e orchestration. Seeds a fully-processed library (no insightface,
# no worker — the data is pre-seeded), starts the API, and runs the Playwright
# golden-path spec that drives the UI: Review -> name a cluster -> People ->
# filter Library by that person -> open the video -> confirm the player streams.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
: "${FRAMEWISE_E2E_DATABASE_URL:?Set this to a dedicated PostgreSQL test database URL}"
export FRAMEWISE_DATABASE_URL="$FRAMEWISE_E2E_DATABASE_URL"

# Fresh temp dirs so each run is deterministic and isolated from $REPO/data.
FRAMEWISE_DATA_DIR="$(mktemp -d)"
FRAMEWISE_SOURCE_ROOTS="$(mktemp -d)"
export FRAMEWISE_DATA_DIR FRAMEWISE_SOURCE_ROOTS

# A free ephemeral port — NEVER a fixed one. A fixed port (e.g. 8000) silently
# collides with a live dev instance: our uvicorn fails to bind, the health
# check is answered by the LIVE server, and Playwright mutates real user data.
E2E_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
export E2E_BASE_URL="http://127.0.0.1:$E2E_PORT"
export FRAMEWISE_ALLOWED_ORIGINS="http://127.0.0.1:$E2E_PORT,http://localhost:$E2E_PORT"

echo "==> FRAMEWISE_DATA_DIR=$FRAMEWISE_DATA_DIR"
echo "==> FRAMEWISE_SOURCE_ROOTS=$FRAMEWISE_SOURCE_ROOTS"
echo "==> E2E_BASE_URL=$E2E_BASE_URL"

# ── 1. Build the SPA ──────────────────────────────────────────────────────────
echo "==> Building SPA..."
(cd "$REPO/frontend" && npm run build)

# ── 2. Migrate the schema, then seed the golden library ───────────────────────
echo "==> Running alembic migrations..."
(
  cd "$REPO/backend"
  # shellcheck disable=SC1091
  . .venv/bin/activate
  FRAMEWISE_DATA_DIR="$FRAMEWISE_DATA_DIR" alembic upgrade head
)

echo "==> Seeding golden library..."
(
  cd "$REPO/backend"
  # shellcheck disable=SC1091
  . .venv/bin/activate
  FRAMEWISE_DATA_DIR="$FRAMEWISE_DATA_DIR" \
  FRAMEWISE_SOURCE_ROOTS="$FRAMEWISE_SOURCE_ROOTS" \
    python "$REPO/scripts/seed_golden.py"
)

# ── 3. Start the API server (no worker — data is pre-seeded) ───────────────────
echo "==> Starting API server..."
(
  cd "$REPO/backend"
  # shellcheck disable=SC1091
  . .venv/bin/activate
  # exec so the captured $! is uvicorn itself (not the subshell), so the trap
  # actually frees port 8000 instead of orphaning the server.
  FRAMEWISE_DATA_DIR="$FRAMEWISE_DATA_DIR" \
  FRAMEWISE_SOURCE_ROOTS="$FRAMEWISE_SOURCE_ROOTS" \
  FRAMEWISE_ALLOWED_ORIGINS="$FRAMEWISE_ALLOWED_ORIGINS" \
    exec uvicorn framewise.api.app:create_app \
      --factory --host 127.0.0.1 --port "$E2E_PORT"
) &
API_PID=$!

cleanup() {
  echo "==> Cleaning up: api=$API_PID"
  kill "$API_PID" 2>/dev/null || true
  wait "$API_PID" 2>/dev/null || true
}
trap cleanup EXIT

# ── 4. Wait for the API to be ready ───────────────────────────────────────────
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

# ── 5. Run the golden-path Playwright spec ────────────────────────────────────
echo "==> Running Playwright golden-path test..."
set +e
(cd "$REPO/frontend" && npx playwright test golden_path)
PLAYWRIGHT_EXIT=$?
set -e

echo "==> Playwright exited with code $PLAYWRIGHT_EXIT"
exit $PLAYWRIGHT_EXIT
