"""Shared test helpers for the reference-image API tests.

Pins the DB to a fresh per-test legacy database file (the dev .env points
FRAMEWISE_DATABASE_URL at a live Postgres that is NOT migrated to head, so API
tests that hit it fail). create_all then builds the full current schema
(including people.cover_crop_sha + person_references). get_engine.cache_clear()
must run AFTER setenv so the new URL is picked up.
"""
from __future__ import annotations

import os

from fastapi.testclient import TestClient

from framewise.api.app import create_app
from framewise.api.deps import get_engine


def make_client(monkeypatch, tmp_path):
    """Build a TestClient against a fresh per-test legacy database DB. Returns (client, eng)."""
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", os.environ["FRAMEWISE_DATABASE_URL"])
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine()
    from framewise.db.models import Base
    Base.metadata.create_all(eng)
    client = TestClient(create_app(serve_spa=False), base_url="http://localhost",
                        raise_server_exceptions=False)
    return client, eng
