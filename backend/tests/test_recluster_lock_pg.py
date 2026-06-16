import os
import pytest
from sqlalchemy import text
from framewise.db.session import make_engine
from framewise.faces.handlers import RECLUSTER_LOCK_KEY

PG = os.environ.get("FRAMEWISE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not PG, reason="no FRAMEWISE_TEST_DATABASE_URL (Postgres)")


def test_recluster_advisory_lock_is_mutually_exclusive():
    """While one transaction holds the recluster advisory lock, a second
    connection cannot also acquire it (pg_try_advisory_xact_lock -> False).
    This is what serializes concurrent recluster_job runs on Postgres."""
    eng = make_engine(PG)
    c1 = eng.connect(); c2 = eng.connect()
    try:
        t1 = c1.begin()
        got1 = c1.execute(text("SELECT pg_try_advisory_xact_lock(:k)"),
                          {"k": RECLUSTER_LOCK_KEY}).scalar()
        assert got1 is True                     # first holder acquires it
        t2 = c2.begin()
        got2 = c2.execute(text("SELECT pg_try_advisory_xact_lock(:k)"),
                          {"k": RECLUSTER_LOCK_KEY}).scalar()
        assert got2 is False                    # second is locked out
        t1.rollback()                            # release
        got3 = c2.execute(text("SELECT pg_try_advisory_xact_lock(:k)"),
                          {"k": RECLUSTER_LOCK_KEY}).scalar()
        assert got3 is True                      # now available
        t2.rollback()
    finally:
        c1.close(); c2.close(); eng.dispose()
