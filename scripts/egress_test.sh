#!/usr/bin/env bash
# Privacy gate: the app must boot with NO network access (proves nothing the
# import/startup path needs phones home). Real per-request egress checks during
# ML processing arrive with Plan 2; Plan 0 has no ML yet, so this asserts the
# foundation boots fully offline.
set -euo pipefail
cd "$(dirname "$0")/.."

docker build -f docker/Dockerfile -t framewise:egress .

docker run --rm --network none -e FRAMEWISE_DATA_DIR=/tmp framewise:egress \
  python -c "from framewise.api.app import create_app; create_app(); print('boot OK offline')"

echo "egress gate: app boots with --network none"
