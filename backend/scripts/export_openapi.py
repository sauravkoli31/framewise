"""Export the Framewise API's OpenAPI schema to <repo-root>/openapi.json.

Run from the backend directory:
    python scripts/export_openapi.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

# Ensure the backend package is importable when run directly.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Set required env vars before importing app code so settings are correct.
_tmpdir = tempfile.mkdtemp(prefix="framewise_export_")
os.environ.setdefault("FRAMEWISE_DATA_DIR", _tmpdir)
os.environ.setdefault("FRAMEWISE_ALLOWED_ORIGINS", "http://127.0.0.1:8000")

from fastapi.testclient import TestClient  # noqa: E402 (after env setup)
from framewise.api.app import create_app  # noqa: E402


def main() -> None:
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000", raise_server_exceptions=True)
    response = client.get("/openapi.json", headers={"Host": "127.0.0.1"})
    response.raise_for_status()
    schema = response.json()

    out_path = Path(__file__).resolve().parents[2] / "openapi.json"
    out_path.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote OpenAPI schema to {out_path}")

    paths = list(schema.get("paths", {}).keys())
    print(f"Paths documented: {paths}")


if __name__ == "__main__":
    main()
