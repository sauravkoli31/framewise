#!/usr/bin/env bash
# docker_smoke.sh — smoke test for framewise Docker image
# Usage: ./scripts/docker_smoke.sh
# Exits non-zero on any failure.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE="framewise:smoke"
CONTAINER="framewise-smoke-$$"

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

echo ""
echo "==> [2/5] Building image ($IMAGE)..."
docker build -f "$REPO_ROOT/docker/Dockerfile" -t "$IMAGE" "$REPO_ROOT"
echo "    build: OK"

echo ""
echo "==> [runtime] Verifying base image clustering imports..."
docker run --rm --entrypoint python "$IMAGE" -c \
    "import cv2, sklearn; from framewise.faces.core import representatives; from framewise.faces.diagnostics import analyze; assert callable(representatives) and callable(analyze)"
echo "    base runtime clustering imports: OK"

echo ""
echo "==> [3/5] Starting container (host port $HOST_PORT → container 8000)..."
docker run -d \
    --name "$CONTAINER" \
    -p "127.0.0.1:${HOST_PORT}:8000" \
    -e FRAMEWISE_DATA_DIR=/data \
    --tmpfs /tmp \
    --tmpfs /data \
    "$IMAGE"

cleanup() {
    echo ""
    echo "==> [cleanup] Removing container $CONTAINER..."
    docker rm -f "$CONTAINER" 2>/dev/null || true
}
trap cleanup EXIT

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
    echo "    WARNING: SPA / → HTTP $SPA_STATUS (dist may not be at expected path)"
fi

echo ""
echo "==> All smoke tests PASSED"
echo ""
echo "Image sizes:"
docker images "$IMAGE"
