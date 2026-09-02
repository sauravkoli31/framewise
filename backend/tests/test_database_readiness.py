import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import framewise.api.app as app_module
from framewise.api.app import create_app
from framewise.db.models import Base
from framewise.db.readiness import DatabaseNotReady, check_database_readiness
from framewise.db.session import make_engine


def test_readiness_accepts_current_schema_and_extensions(test_schema_url):
    engine = make_engine(test_schema_url)
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(text(
            "UPDATE alembic_version SET version_num = '20260903_review_perf'"
        ))
    check_database_readiness(engine)


def test_startup_rejects_missing_revision(test_schema_url):
    engine = make_engine(test_schema_url)
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE alembic_version"))
    with pytest.raises(DatabaseNotReady, match="revision"):
        create_app(serve_spa=False)


def test_health_returns_503_when_database_probe_fails(test_schema_url, monkeypatch):
    engine = make_engine(test_schema_url)
    Base.metadata.create_all(engine)
    app = create_app(serve_spa=False)

    def unavailable(_engine):
        raise DatabaseNotReady("database unavailable")

    monkeypatch.setattr(app_module, "check_database_readiness", unavailable)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json()["data"]["status"] == "unavailable"
