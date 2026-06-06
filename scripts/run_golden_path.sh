#!/usr/bin/env bash
# Golden-path e2e orchestration. Seeds a fully-processed library (no insightface,
# no worker — the data is pre-seeded), starts the API, and runs the Playwright
# golden-path spec that drives the UI: Review -> name a cluster -> People ->
# filter Library by that person -> open the video -> confirm the player streams.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"

# Fresh temp dirs so each run is deterministic and isolated from $REPO/data.
FRAMEWISE_DATA_DIR="$(mktemp -d)"
FRAMEWISE_SOURCE_ROOTS="$(mktemp -d)"
export FRAMEWISE_DATA_DIR FRAMEWISE_SOURCE_ROOTS
export FRAMEWISE_ALLOWED_ORIGINS="http://127.0.0.1:8000,http://localhost:8000"

echo "==> FRAMEWISE_DATA_DIR=$FRAMEWISE_DATA_DIR"
echo "==> FRAMEWISE_SOURCE_ROOTS=$FRAMEWISE_SOURCE_ROOTS"

# ── 1. Build the SPA ──────────────────────────────────────────────────────────
echo "==> Building SPA..."
(cd "$REPO/frontend" && npm run build)

# ── 2. Migrate the schema, then seed the golden library ───────────────────────
echo "==> Running alembic migrations..."
(
  cd "$REPO/backend"
  # shellcheck disable=SC1091
  . .venv/bin/activate
  FRAMEWISE_DATA_DIR="$FRAMEWISE_DATA_DIR" \
    alembic -x "url=sqlite:///$FRAMEWISE_DATA_DIR/framewise.db" upgrade head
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
      --factory --host 127.0.0.1 --port 8000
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
until curl -sf -H "Host: 127.0.0.1" "http://127.0.0.1:8000/api/health" > /dev/null 2>&1; do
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
