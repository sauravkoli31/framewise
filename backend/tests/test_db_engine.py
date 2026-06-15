from sqlalchemy import text
from sqlalchemy.pool import QueuePool

from framewise.db.session import make_engine


def test_sqlite_engine_applies_pragmas(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path}/t.db")
    with eng.connect() as c:
        assert c.execute(text("PRAGMA journal_mode")).scalar().lower() == "wal"
        assert int(c.execute(text("PRAGMA busy_timeout")).scalar()) >= 5000
        assert int(c.execute(text("PRAGMA foreign_keys")).scalar()) == 1


def test_postgres_engine_uses_queuepool_and_no_sqlite_pragmas():
    # Engine creation is lazy (no connection), so this needs no running Postgres;
    # it only needs the psycopg driver importable.
    eng = make_engine("postgresql+psycopg://u:p@localhost:5432/db")
    assert eng.dialect.name == "postgresql"
    assert isinstance(eng.pool, QueuePool)
    assert eng.pool._pre_ping is True
