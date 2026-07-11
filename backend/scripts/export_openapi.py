"""Export the Framewise API's OpenAPI schema to <repo-root>/openapi.json.

The committed openapi.json is the documented API contract; backend/tests/
test_openapi_drift.py fails if it falls out of sync with what the app
actually serves. Regenerate it after any route/schema change:

    make export-openapi
    # or, from the backend directory:
    python scripts/export_openapi.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

# Ensure the backend package is importable when run directly (from backend/
# or from the repo root via `python backend/scripts/export_openapi.py`).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Isolate from the developer's local backend/.env (live DB URL, remote-ML
# config, real source roots) so the export is reproducible regardless of cwd
# or machine. Nothing in the schema's content actually depends on these
# today (no route is conditionally registered based on Settings), but
# pinning them keeps the exporter independent of environment drift.
_tmpdir = tempfile.mkdtemp(prefix="framewise_export_")
os.environ.setdefault("FRAMEWISE_DATA_DIR", _tmpdir)
os.environ.setdefault("FRAMEWISE_ALLOWED_ORIGINS", "http://127.0.0.1:8000")

from framewise.api.app import create_app  # noqa: E402 (after env setup)


def build_schema() -> dict:
    """Build the OpenAPI schema the same way backend/tests/test_openapi_drift.py
    does: a freshly constructed app (FastAPI caches ``.openapi_schema`` on the
    instance, so reusing an app risks comparing against a stale cached
    schema) with the SPA static mount excluded (``serve_spa=False``) so the
    export doesn't depend on whether ``frontend/dist`` happens to exist
    locally."""
    app = create_app(serve_spa=False)
    return app.openapi()


def main() -> None:
    schema = build_schema()
    # sort_keys makes the output byte-for-byte deterministic across runs/
    # machines so the committed file only changes when the schema actually
    # changes (not due to incidental dict-ordering differences).
    serialized = json.dumps(schema, indent=2, sort_keys=True) + "\n"

    out_path = Path(__file__).resolve().parents[2] / "openapi.json"
    out_path.write_text(serialized, encoding="utf-8")

    paths = sorted(schema.get("paths", {}))
    print(f"Wrote OpenAPI schema to {out_path} ({len(paths)} paths)")


if __name__ == "__main__":
    main()
