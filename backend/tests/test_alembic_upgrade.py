import os
from pathlib import Path

import pytest
from alembic.config import Config
from alembic import command
from sqlalchemy import create_engine, inspect, text

BACKEND = Path(__file__).resolve().parents[1]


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
