"""Query-path indexes (DB index audit, 2026-07-11).

Every index added by the query-indexes migration must be present BOTH in the ORM
metadata (``Base.metadata.create_all`` — the schema the unit tests run against) and
after ``alembic upgrade head`` (the schema production/Postgres gets), and must be
removed on downgrade. Keeping both in lockstep is what stops create_all-SQLite and
migrated-Postgres from silently diverging (the sha-index migration established this
name-matching convention).
"""
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from framewise.db.models import Base
from framewise.db.session import make_engine

BACKEND = Path(__file__).resolve().parents[1]

_REV_QUERY_INDEXES = "f2a3b4c5d6e7"
_REV_QUERY_INDEXES_PARENT = "9f3a1c7b2e84"

# (table, index_name) for every index the query-indexes migration adds. Names match
# the ORM Index() names so create_all and the migration produce identical schemas.
_EXPECTED = [
    ("videos", "ix_videos_abs_path"),
    ("videos", "ix_videos_fs_created"),
    ("videos", "ix_videos_deleted_added"),
    ("videos", "ix_videos_size"),
    ("jobs", "ix_jobs_type_status"),
    ("jobs", "ix_jobs_finished_at"),
    ("face_clusters", "ix_face_clusters_status"),
    ("face_clusters", "ix_face_clusters_person_id"),
    ("faces", "ix_faces_frame_id"),
    ("faces", "ix_faces_locked_person"),
    ("watch_history", "ix_watch_history_watched_at"),
]


def _alembic_cfg() -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "framewise" / "alembic"))
    return cfg


def test_orm_metadata_has_query_indexes(tmp_path):
    """create_all (used by every schema unit test) builds each audited index."""
    eng = make_engine(f"sqlite:///{tmp_path}/orm.db")
    Base.metadata.create_all(eng)
    insp = inspect(eng)
    for table, name in _EXPECTED:
        names = {ix["name"] for ix in insp.get_indexes(table)}
        assert name in names, f"{name} missing from create_all({table}) — ORM/migration drift"


def test_query_indexes_migration_roundtrip(tmp_path, monkeypatch):
    """Upgrade creates every audited index; downgrade to the parent removes them."""
    url = f"sqlite:///{tmp_path}/qi.db"
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", url)
    cfg = _alembic_cfg()

    command.upgrade(cfg, _REV_QUERY_INDEXES)
    insp = inspect(create_engine(url))
    for table, name in _EXPECTED:
        got = {ix["name"] for ix in insp.get_indexes(table)}
        assert name in got, f"{name} must exist on {table} after upgrade to {_REV_QUERY_INDEXES}"

    command.downgrade(cfg, _REV_QUERY_INDEXES_PARENT)
    insp2 = inspect(create_engine(url))
    for table, name in _EXPECTED:
        got = {ix["name"] for ix in insp2.get_indexes(table)}
        assert name not in got, f"{name} must be gone after downgrade to {_REV_QUERY_INDEXES_PARENT}"
