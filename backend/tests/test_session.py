import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from framewise.db.session import make_engine


def test_pragmas_applied(tmp_db_url):
    eng = make_engine(tmp_db_url)
    with eng.connect() as c:
        assert c.execute(text("PRAGMA journal_mode")).scalar().lower() == "wal"
        assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert c.execute(text("PRAGMA busy_timeout")).scalar() >= 5000


def test_read_only_engine_blocks_writes(tmp_db_url):
    make_engine(tmp_db_url)  # create file in wal
    ro = make_engine(tmp_db_url, read_only=True)
    with ro.connect() as c:
        with pytest.raises(OperationalError):
            c.execute(text("CREATE TABLE x(id int)"))
