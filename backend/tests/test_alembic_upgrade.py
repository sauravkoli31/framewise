import os
from pathlib import Path

import pytest
from alembic.config import Config
from alembic import command
from sqlalchemy import create_engine, inspect, text

BACKEND = Path(__file__).resolve().parents[1]

# Revision IDs used by round-trip tests.  Anchored here so the tests stay
# correct regardless of chain position (i.e. no positional "-1" downgrades).
_REV_PERSON_REFERENCES = "b1c2d3e4f5a6"    # person_references + people.cover_crop_sha
_REV_PERSON_REFERENCES_PARENT = "a2b3c4d5e6f7"   # downgrade target removes b1c2d3e4f5a6

_REV_SOURCE_OP_COLUMNS = "7d2e9a4f1b63"    # source op columns (op_worker_id etc.)
_REV_SOURCE_OP_COLUMNS_PARENT = "c2d3e4f5a6b7"   # downgrade target removes 7d2e9a4f1b63

_REV_SHA_INDEXES = "9f3a1c7b2e84"          # sha indexes on content-addressed columns
_REV_SHA_INDEXES_PARENT = "7d2e9a4f1b63"   # downgrade target removes 9f3a1c7b2e84

_REV_HERO_FAILED = "a3b4c5d6e7f8"          # face_clusters.hero_failed marker (issue #23)
_REV_HERO_FAILED_PARENT = "f2a3b4c5d6e7"   # downgrade target removes a3b4c5d6e7f8


def _alembic_cfg() -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "framewise" / "alembic"))
    return cfg


def test_upgrade_head_sqlite(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path}/t.db"
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", url)   # env.py reads this via settings
    command.upgrade(_alembic_cfg(), "head")
    insp = inspect(create_engine(url))
    assert "faces" in insp.get_table_names() and "jobs" in insp.get_table_names()


def test_person_references_migration_roundtrip(tmp_path, monkeypatch):
    """person_references table + people.cover_crop_sha present after upgrading
    to b1c2d3e4f5a6; gone after downgrading back to its parent (a2b3c4d5e6f7).

    Uses a revision-anchored downgrade target so the test is independent of
    chain position — no positional '-1' that would break whenever a newer
    migration is appended to HEAD.
    """
    url = f"sqlite:///{tmp_path}/pr.db"
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", url)
    cfg = _alembic_cfg()

    command.upgrade(cfg, _REV_PERSON_REFERENCES)
    insp = inspect(create_engine(url))
    assert "person_references" in insp.get_table_names(), \
        "person_references table must exist after upgrade to b1c2d3e4f5a6"
    people_cols = {c["name"] for c in insp.get_columns("people")}
    assert "cover_crop_sha" in people_cols, \
        "people.cover_crop_sha must exist after upgrade to b1c2d3e4f5a6"

    command.downgrade(cfg, _REV_PERSON_REFERENCES_PARENT)
    insp2 = inspect(create_engine(url))
    assert "person_references" not in insp2.get_table_names(), \
        "person_references table must be gone after downgrade to a2b3c4d5e6f7"
    people_cols2 = {c["name"] for c in insp2.get_columns("people")}
    assert "cover_crop_sha" not in people_cols2, \
        "people.cover_crop_sha must be gone after downgrade to a2b3c4d5e6f7"


def test_source_op_columns_migration_roundtrip(tmp_path, monkeypatch):
    """op_worker_id / op_lease_until / op_job_id columns present on sources
    after upgrading to 7d2e9a4f1b63; gone after downgrading to its parent
    (c2d3e4f5a6b7).  Revision-anchored so the test is chain-position-independent.
    """
    url = f"sqlite:///{tmp_path}/soc.db"
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", url)
    cfg = _alembic_cfg()

    command.upgrade(cfg, _REV_SOURCE_OP_COLUMNS)
    insp = inspect(create_engine(url))
    sources_cols = {c["name"] for c in insp.get_columns("sources")}
    for col in ("op_worker_id", "op_lease_until", "op_job_id"):
        assert col in sources_cols, \
            f"sources.{col} must exist after upgrade to {_REV_SOURCE_OP_COLUMNS}"

    command.downgrade(cfg, _REV_SOURCE_OP_COLUMNS_PARENT)
    insp2 = inspect(create_engine(url))
    sources_cols2 = {c["name"] for c in insp2.get_columns("sources")}
    for col in ("op_worker_id", "op_lease_until", "op_job_id"):
        assert col not in sources_cols2, \
            f"sources.{col} must be gone after downgrade to {_REV_SOURCE_OP_COLUMNS_PARENT}"


def test_sha_indexes_migration_roundtrip(tmp_path, monkeypatch):
    """sha indexes created after upgrading to 9f3a1c7b2e84; removed after
    downgrading to its parent (7d2e9a4f1b63).  Revision-anchored.

    We check a representative subset: ix_faces_crop_sha and
    ix_person_references_crop_sha (the two that are new relative to master's
    holder list).
    """
    url = f"sqlite:///{tmp_path}/sha.db"
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", url)
    cfg = _alembic_cfg()

    command.upgrade(cfg, _REV_SHA_INDEXES)
    insp = inspect(create_engine(url))
    faces_indexes = {idx["name"] for idx in insp.get_indexes("faces")}
    assert "ix_faces_crop_sha" in faces_indexes, \
        "ix_faces_crop_sha must exist after upgrade to 9f3a1c7b2e84"
    pr_indexes = {idx["name"] for idx in insp.get_indexes("person_references")}
    assert "ix_person_references_crop_sha" in pr_indexes, \
        "ix_person_references_crop_sha must exist after upgrade to 9f3a1c7b2e84"

    command.downgrade(cfg, _REV_SHA_INDEXES_PARENT)
    insp2 = inspect(create_engine(url))
    faces_indexes2 = {idx["name"] for idx in insp2.get_indexes("faces")}
    assert "ix_faces_crop_sha" not in faces_indexes2, \
        "ix_faces_crop_sha must be gone after downgrade to 7d2e9a4f1b63"
    pr_indexes2 = {idx["name"] for idx in insp2.get_indexes("person_references")}
    assert "ix_person_references_crop_sha" not in pr_indexes2, \
        "ix_person_references_crop_sha must be gone after downgrade to 7d2e9a4f1b63"


def test_hero_failed_migration_roundtrip(tmp_path, monkeypatch):
    """face_clusters.hero_failed present after upgrading to a3b4c5d6e7f8; gone after
    downgrading back to its parent (f2a3b4c5d6e7).  Revision-anchored so the test
    is independent of chain position.
    """
    url = f"sqlite:///{tmp_path}/hf.db"
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", url)
    cfg = _alembic_cfg()

    command.upgrade(cfg, _REV_HERO_FAILED)
    insp = inspect(create_engine(url))
    cols = {c["name"] for c in insp.get_columns("face_clusters")}
    assert "hero_failed" in cols, \
        "face_clusters.hero_failed must exist after upgrade to a3b4c5d6e7f8"

    command.downgrade(cfg, _REV_HERO_FAILED_PARENT)
    insp2 = inspect(create_engine(url))
    cols2 = {c["name"] for c in insp2.get_columns("face_clusters")}
    assert "hero_failed" not in cols2, \
        "face_clusters.hero_failed must be gone after downgrade to f2a3b4c5d6e7"


@pytest.mark.skipif(not os.environ.get("FRAMEWISE_TEST_DATABASE_URL"),
                    reason="no Postgres test URL")
def test_upgrade_head_postgres(monkeypatch):
    url = os.environ["FRAMEWISE_TEST_DATABASE_URL"]
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", url)
    from framewise.db.models import Base
    eng = create_engine(url)
    Base.metadata.drop_all(eng)   # drop ORM tables
    with eng.connect() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
        conn.commit()
    eng.dispose()
    command.upgrade(_alembic_cfg(), "head")
    insp = inspect(create_engine(url))
    assert "faces" in insp.get_table_names() and "jobs" in insp.get_table_names()
