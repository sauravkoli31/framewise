import os
import pytest
from sqlalchemy import text
from framewise.db.session import make_engine
from framewise.faces.handlers import RECLUSTER_LOCK_KEY

PG = os.environ.get("FRAMEWISE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not PG, reason="no FRAMEWISE_TEST_DATABASE_URL (Postgres)")


def test_recluster_advisory_lock_is_mutually_exclusive():
    """While one connection holds the recluster advisory lock, a second connection
    cannot also acquire it (pg_try_advisory_lock -> False). This is what serializes
    concurrent recluster_job runs on Postgres.

    Issue #7 switched recluster_job from a TRANSACTION-scoped lock
    (pg_advisory_xact_lock, released on commit) to a SESSION-scoped lock
    (pg_advisory_lock + pg_advisory_unlock) so serialization survives the
    intermediate commits the handler now makes between its heavy phases. A
    session-scoped lock is held by the CONNECTION until it is explicitly unlocked
    (or the connection closes) — it does NOT release on commit/rollback — so this
    test releases it explicitly, exactly as the handler's ``finally`` does."""
    eng = make_engine(PG)
    c1 = eng.connect(); c2 = eng.connect()
    try:
        got1 = c1.execute(text("SELECT pg_try_advisory_lock(:k)"),
                          {"k": RECLUSTER_LOCK_KEY}).scalar()
        assert got1 is True                     # first holder acquires it
        got2 = c2.execute(text("SELECT pg_try_advisory_lock(:k)"),
                          {"k": RECLUSTER_LOCK_KEY}).scalar()
        assert got2 is False                    # second is locked out

        # A session lock is NOT released by commit (proving it survives the
        # handler's mid-pipeline commits); only pg_advisory_unlock frees it.
        c1.commit()
        still_locked = c2.execute(text("SELECT pg_try_advisory_lock(:k)"),
                                  {"k": RECLUSTER_LOCK_KEY}).scalar()
        assert still_locked is False            # commit did NOT drop the lock

        c1.execute(text("SELECT pg_advisory_unlock(:k)"),
                   {"k": RECLUSTER_LOCK_KEY})    # explicit release (as in finally)
        got3 = c2.execute(text("SELECT pg_try_advisory_lock(:k)"),
                          {"k": RECLUSTER_LOCK_KEY}).scalar()
        assert got3 is True                      # now available to the second
        c2.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": RECLUSTER_LOCK_KEY})
    finally:
        c1.close(); c2.close(); eng.dispose()
