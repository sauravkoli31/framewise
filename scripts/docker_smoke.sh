#!/usr/bin/env bash
# docker_smoke.sh — smoke test for framewise Docker image
# Usage: ./scripts/docker_smoke.sh
# Exits non-zero on any failure.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE="framewise:smoke"
CONTAINER="framewise-smoke-$$"
DB_CONTAINER="framewise-smoke-db-$$"
NETWORK="framewise-smoke-net-$$"
DB_PASSWORD="framewise-smoke-password"

cleanup() {
    echo ""
    echo "==> [cleanup] Removing smoke containers and network..."
    docker rm -f "$CONTAINER" "$DB_CONTAINER" 2>/dev/null || true
    docker network rm "$NETWORK" 2>/dev/null || true
}
trap cleanup EXIT

# Pick a free port (prefer 8000, fall back to a random high port)
if ! lsof -ti:8000 >/dev/null 2>&1; then
    HOST_PORT=8000
else
    # Find a free port by letting the OS assign one
    HOST_PORT=$(python3 -c "import socket; s=socket.socket(); s.bind(('',0)); print(s.getsockname()[1]); s.close()")
    echo "    NOTE: port 8000 is in use, using port $HOST_PORT for this smoke run"
fi

echo "==> [1/5] Validating docker-compose config..."
docker compose -f "$REPO_ROOT/docker/docker-compose.yml" config >/dev/null
echo "    compose config: OK"

COMPOSE_JSON=$(docker compose -f "$REPO_ROOT/docker/docker-compose.yml" config --format json)
python3 -c '
import json, sys
services = json.loads(sys.argv[1])["services"]
assert services["api"]["build"]["target"] == "app"
assert services["worker"]["build"]["target"] == "app"
assert services["detect-worker"]["build"]["target"] == "app"
assert services["worker"]["environment"]["FRAMEWISE_WORKER_ROLE"] == "general"
assert services["worker"]["environment"]["FRAMEWISE_WORKER_CONCURRENCY"] == "1"
assert services["detect-worker"]["environment"]["FRAMEWISE_WORKER_ROLE"] == "detect"
assert services["detect-worker"]["environment"]["FRAMEWISE_WORKER_CONCURRENCY"] == "1"
' "$COMPOSE_JSON"
echo "    dedicated worker lanes: OK"

echo ""
echo "==> [2/5] Building image ($IMAGE)..."
docker build --target app -f "$REPO_ROOT/docker/Dockerfile" -t "$IMAGE" "$REPO_ROOT"
echo "    build: OK"

echo ""
echo "==> [runtime] Verifying base image clustering imports..."
docker run --rm --entrypoint python "$IMAGE" -c \
    "import cv2, sklearn; from framewise.faces.core import representatives; from framewise.faces.diagnostics import analyze; assert callable(representatives) and callable(analyze)"
echo "    base runtime clustering imports: OK"

echo ""
echo "==> [database] Starting isolated pgvector database..."
docker network create "$NETWORK" >/dev/null
docker run -d \
    --name "$DB_CONTAINER" \
    --network "$NETWORK" \
    -e POSTGRES_DB=framewise \
    -e POSTGRES_USER=framewise \
    -e POSTGRES_PASSWORD="$DB_PASSWORD" \
    pgvector/pgvector:pg17 >/dev/null

DB_DEADLINE=$(( $(date +%s) + 30 ))
until docker exec "$DB_CONTAINER" pg_isready -U framewise -d framewise >/dev/null 2>&1; do
    if [[ $(date +%s) -ge $DB_DEADLINE ]]; then
        echo "ERROR: smoke PostgreSQL did not become ready within 30 seconds"
        docker logs "$DB_CONTAINER"
        exit 1
    fi
    sleep 1
done
echo "    pgvector database: ready"

echo ""
echo "==> [3/5] Starting container (host port $HOST_PORT → container 8000)..."
docker run -d \
    --name "$CONTAINER" \
    --network "$NETWORK" \
    -p "127.0.0.1:${HOST_PORT}:8000" \
    -e FRAMEWISE_DATA_DIR=/data \
    -e "FRAMEWISE_DATABASE_URL=postgresql+psycopg://framewise:${DB_PASSWORD}@${DB_CONTAINER}:5432/framewise" \
    --tmpfs /tmp \
    --tmpfs /data \
    "$IMAGE"

BASE_URL="http://127.0.0.1:${HOST_PORT}"

echo ""
echo "==> [4/5] Waiting for /api/health to return HTTP 200 (up to 30s)..."
HEALTH_URL="${BASE_URL}/api/health"
DEADLINE=$(( $(date +%s) + 30 ))
while true; do
    if curl -fsS "$HEALTH_URL" -o /tmp/health_resp.json 2>/dev/null; then
        echo "    /api/health is up"
        break
    fi
    if [[ $(date +%s) -ge $DEADLINE ]]; then
        echo "ERROR: /api/health did not return 200 within 30 seconds"
        echo "Container logs:"
        docker logs "$CONTAINER"
        exit 1
    fi
    sleep 1
done

echo ""
echo "==> [5/5] Asserting health response contains ok:true..."
HEALTH_OK=$(python3 -c "import json,sys; d=json.load(open('/tmp/health_resp.json')); sys.exit(0 if d.get('ok') is True else 1)" 2>/dev/null && echo "true" || echo "false")
if [[ "$HEALTH_OK" != "true" ]]; then
    echo "ERROR: health response does not contain ok:true"
    cat /tmp/health_resp.json
    exit 1
fi
echo "    ok:true assertion: PASSED"

echo ""
echo "==> [bonus] Checking SPA serving at / ..."
SPA_STATUS=$(curl -so /dev/null -w "%{http_code}" "${BASE_URL}/" 2>/dev/null || echo "000")
if [[ "$SPA_STATUS" == "200" ]]; then
    echo "    SPA / → HTTP $SPA_STATUS: OK"
else
    echo "ERROR: SPA / → HTTP $SPA_STATUS (dist not served from the app image)"
    exit 1
fi

echo ""
echo "==> All smoke tests PASSED"
echo ""
echo "Image sizes:"
docker images "$IMAGE"
