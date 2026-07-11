"""Guards against drift between the committed <repo-root>/openapi.json and
the schema the FastAPI app actually serves.

Before this test existed, the only contract test (test_contract.py) loaded
its schema from the LIVE app via schemathesis' ``from_asgi``, so it only ever
validated the app against itself — the committed openapi.json (consumed by
external clients / frontend codegen) could drift arbitrarily without any
test catching it. This test closes that gap by comparing the two directly.

If this test fails, the documented contract is stale. Regenerate it with:

    make export-openapi
    # or: python backend/scripts/export_openapi.py

and commit the result.
"""
from __future__ import annotations

import json
from pathlib import Path

from framewise.api.app import create_app

_REPO_ROOT = Path(__file__).resolve().parents[2]
_OPENAPI_JSON = _REPO_ROOT / "openapi.json"

_REGEN_HINT = (
    "openapi.json is out of sync with the schema the app actually serves "
    "(contract drift). Regenerate it with `make export-openapi` "
    "(or `python backend/scripts/export_openapi.py` from the backend "
    "directory) and commit the result."
)


def _live_schema() -> dict:
    """Build the schema the same way scripts/export_openapi.py does: a
    freshly constructed app (FastAPI caches ``.openapi_schema`` on the
    instance, so reusing an app shared with another test module risks
    comparing against a stale cached schema) with the SPA static mount
    excluded (``serve_spa=False``), matching the exporter exactly."""
    app = create_app(serve_spa=False)
    return app.openapi()


def test_openapi_json_matches_app_schema():
    assert _OPENAPI_JSON.exists(), (
        f"{_OPENAPI_JSON} is missing. Generate it with `make export-openapi` "
        "(or `python backend/scripts/export_openapi.py`) and commit it."
    )

    committed = json.loads(_OPENAPI_JSON.read_text(encoding="utf-8"))
    live = _live_schema()

    # Compare parsed objects, not raw text — key ordering / trailing
    # whitespace differences are not drift. (The exporter still writes with
    # sort_keys=True so real diffs are readable and stable in git history.)
    assert committed == live, _REGEN_HINT


def test_exporter_serialization_round_trips():
    """The exporter serializes with json.dumps(schema, indent=2,
    sort_keys=True) + "\\n". Confirm that round-trips to exactly the schema
    the app produces, so a byte-for-byte-correct committed file is
    guaranteed to compare equal in test_openapi_json_matches_app_schema
    above (i.e. the two tests can't disagree)."""
    live = _live_schema()
    serialized = json.dumps(live, indent=2, sort_keys=True) + "\n"
    assert json.loads(serialized) == live
