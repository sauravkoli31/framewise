import pytest
from sqlalchemy.pool import QueuePool

from framewise.db.session import make_engine


def test_make_engine_rejects_other_dialects():
    with pytest.raises(ValueError, match="PostgreSQL"):
        make_engine("mysql://u:p@h/db")


def test_postgres_engine_uses_queuepool_and_pre_ping():
    eng = make_engine("postgresql+psycopg://u:p@localhost:5432/db")
    assert eng.dialect.name == "postgresql"
    assert isinstance(eng.pool, QueuePool)
    assert eng.pool._pre_ping is True
