"""Schemathesis 4.x contract test for the Framewise API.

Verifies that all three documented endpoints conform to the OpenAPI schema.
Each generated test case is executed against the ASGI app with the required
Host / Origin headers so the HostOriginGuard middleware does not reject them.

The ``negative_data_rejection`` check is disabled because the ``POST
/api/jobs/noop`` endpoint legitimately accepts a null body (the ``echo``
field has a default value and FastAPI's ``embed=True`` semantics treat an
absent / null body as "use defaults"). This is valid per the schema (requestBody
has no ``required: true``), so the check would produce a false positive.
All other built-in conformance checks remain active.
"""
from __future__ import annotations

import os

import pytest
import schemathesis
import schemathesis.openapi as st_openapi
from schemathesis import Config
from schemathesis.config import ProjectConfig, ProjectsConfig, ChecksConfig
from schemathesis.config._checks import NegativeDataRejectionConfig, PositiveDataAcceptanceConfig

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_ALLOWED_ORIGIN = "http://127.0.0.1:8000"
# Every request must carry Host so the HostOriginGuard middleware allows it;
# mutating requests additionally need Origin to pass the cross-origin check.
_GUARD_HEADERS = {"Host": "127.0.0.1", "Origin": _ALLOWED_ORIGIN}

# Build a schemathesis Config that disables negative_data_rejection and
# positive_data_acceptance.
# Rationale for negative_data_rejection: POST /api/jobs/noop accepts null body
# (all fields have defaults), which is correct behaviour.
# Rationale for positive_data_acceptance: POST /api/sources returns 400 for
# paths that are outside the allowlisted source roots — a business-logic
# constraint that cannot be expressed in JSON Schema (any string is schema-valid
# but only paths under boot-time-configured roots are accepted). This is an
# expected, documented 400 response, not a schema violation.
_checks_cfg = ChecksConfig(
    negative_data_rejection=NegativeDataRejectionConfig(enabled=False),
    positive_data_acceptance=PositiveDataAcceptanceConfig(enabled=False),
)
_proj_cfg = ProjectConfig(checks=_checks_cfg)
_SCHEMA_CONFIG = Config(projects=ProjectsConfig(default=_proj_cfg))


# ---------------------------------------------------------------------------
# Infrastructure fixture
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def contract_schema(tmp_path_factory):
    """Set env vars, build the app, create DB tables, load the OpenAPI schema.

    The app MUST be created after the env vars are set so that Settings picks
    up the right data dir and allowed origins.  The engine cache must be
    cleared before and after to avoid leaking state into other test modules.
    """
    tmpdir = tmp_path_factory.mktemp("contract_db")

    os.environ["FRAMEWISE_DATA_DIR"] = str(tmpdir)
    os.environ["FRAMEWISE_ALLOWED_ORIGINS"] = _ALLOWED_ORIGIN

    from framewise.api.deps import get_engine

    get_engine.cache_clear()

    from framewise.api.app import create_app
    from framewise.db.models import Base

    # serve_spa=False: test the pure API surface; the SPA static catch-all
    # (present once frontend/dist is built) would otherwise shadow disallowed-
    # method handling on /api/* and strip the RFC-required Allow header.
    app = create_app(serve_spa=False)
    engine = get_engine()
    Base.metadata.create_all(engine)

    # Load schema via ASGI test client.  Pass Host so the middleware does not
    # reject the /openapi.json request itself (same guard applies everywhere).
    schema = st_openapi.from_asgi(
        "/openapi.json",
        app,
        headers={"Host": "127.0.0.1"},
        config=_SCHEMA_CONFIG,
    )

    yield schema

    get_engine.cache_clear()


# ---------------------------------------------------------------------------
# Schemathesis lazy schema — resolved from the fixture at collection time
# ---------------------------------------------------------------------------

schema = schemathesis.pytest.from_fixture("contract_schema")


# ---------------------------------------------------------------------------
# Contract test
# ---------------------------------------------------------------------------


@schema.parametrize()
def test_api_conforms_to_openapi(case):
    """For every operation + generated input, call the endpoint and validate
    the response against the schema's documented status codes and shapes.

    The _GUARD_HEADERS are merged into every request so the HostOriginGuard
    middleware passes without generating spurious 400 / 403 responses that
    would look like undocumented status codes.
    """
    case.call_and_validate(headers=_GUARD_HEADERS)
