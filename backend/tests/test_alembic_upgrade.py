from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from framewise.db.session import make_engine

BACKEND = Path(__file__).resolve().parents[1]


def _config() -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "framewise" / "alembic"))
    return config


def _upgrade(test_schema_url):
    engine = make_engine(test_schema_url)
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE alembic_version"))
    engine.dispose()
    command.upgrade(_config(), "head")
    return make_engine(test_schema_url)


def test_single_baseline_creates_complete_schema(test_schema_url):
    engine = _upgrade(test_schema_url)
    tables = set(inspect(engine).get_table_names())
    assert {
        "sources",
        "videos",
        "faces",
        "face_clusters",
        "person_references",
        "jobs",
        "job_logs",
        "alembic_version",
    } <= tables
    with engine.connect() as connection:
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "20260829_pgvector"


def test_baseline_creates_extensions_and_native_types(test_schema_url):
    engine = _upgrade(test_schema_url)
    with engine.connect() as connection:
        extensions = set(
            connection.execute(
                text("SELECT extname FROM pg_extension WHERE extname IN ('vector', 'pg_trgm')")
            ).scalars()
        )
        face_embedding = connection.execute(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = 'faces'::regclass AND attname = 'embedding'"
            )
        ).scalar_one()
        face_bbox = connection.execute(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = 'faces'::regclass AND attname = 'bbox'"
            )
        ).scalar_one()
    assert extensions == {"vector", "pg_trgm"}
    assert face_embedding == "vector(512)"
    assert face_bbox == "real[]"


def test_baseline_downgrade_removes_application_tables(test_schema_url):
    engine = _upgrade(test_schema_url)
    command.downgrade(_config(), "base")
    tables = set(inspect(engine).get_table_names())
    assert tables.isdisjoint({"sources", "videos", "faces", "jobs", "people"})
