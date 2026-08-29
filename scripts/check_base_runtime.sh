#!/usr/bin/env bash
# Verify that a base-only backend install supports every module imported by the
# production API and worker when inference is delegated to the GPU service.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT/backend"

uv run --isolated --no-dev python - <<'PY'
import cv2
import httpx
import sklearn

from framewise.faces.core import representatives
from framewise.faces.diagnostics import analyze

assert callable(representatives)
assert callable(analyze)
print("base runtime clustering imports: OK")
PY
