from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from framewise.db.session import make_engine

BACKEND = Path(__file__).resolve().parents[1]


def _config(database_url: str | None = None) -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "framewise" / "alembic"))
    if database_url is not None:
        config.attributes["database_url"] = database_url
    return config


def _upgrade(test_schema_url):
    engine = make_engine(test_schema_url)
    with engine.connect() as connection:
        # Keep the schema-local table present so search_path cannot fall through
        # to a public revision table left by a separate CLI migration check.
        connection.execute(text("DELETE FROM alembic_version"))
        connection.commit()
        config = _config(test_schema_url)
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    return engine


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
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "20260905_face_debug"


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


def test_review_performance_migration_adds_observability_and_indexes(test_schema_url):
    engine = _upgrade(test_schema_url)
    with engine.connect() as connection:
        extensions = set(connection.execute(text(
            "SELECT extname FROM pg_extension WHERE extname = 'pg_stat_statements'"
        )).scalars())
        indexes = set(connection.execute(text(
            "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema() "
            "AND tablename = 'faces'"
        )).scalars())
    assert extensions == {"pg_stat_statements"}
    assert {
        "ix_faces_cluster_video",
        "ix_faces_cluster_score",
        "ix_faces_person_rep_input",
        "ix_faces_det_score_id",
    } <= indexes


def test_baseline_downgrade_removes_application_tables(test_schema_url):
    engine = _upgrade(test_schema_url)
    with engine.connect() as connection:
        config = _config(test_schema_url)
        config.attributes["connection"] = connection
        command.downgrade(config, "base")
    tables = set(inspect(engine).get_table_names())
    assert tables.isdisjoint({"sources", "videos", "faces", "jobs", "people"})
