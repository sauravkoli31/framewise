import os

import pytest
from sqlalchemy import text

from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video
from framewise.sources.service import purge_source, SOURCE_OP_LOCK_NS

PG = os.environ.get("FRAMEWISE_TEST_DATABASE_URL")


@pytest.mark.skipif(not PG, reason="Postgres-only: advisory locks are a no-op on legacy database")
def test_purge_source_holds_advisory_lock_until_commit(tmp_path):
    # Regression: deleting a source while a SCAN_SOURCE concurrently upserts its
    # videos used to FK-violate (videos_source_id_fkey) on DELETE FROM sources —
    # the scan inserted a video between purge's video-delete and the source-delete.
    # purge_source now holds a txn-scoped advisory lock (SOURCE_OP_LOCK_NS, source_id)
    # for the whole delete, and scan_source takes the SAME lock, so the two can't
    # interleave. This proves the lock is held across purge_source until commit.
    eng = make_engine(PG)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    try:
        with Session() as setup:
            src = Source(label="t", root_path="/t"); setup.add(src); setup.flush()
            sid = src.id
            setup.add(Video(source_id=sid, abs_path="/t/v", content_hash="h", filename="v.mp4"))
            setup.commit()

        with Session() as deleter:
            purge_source(deleter, sid, tmp_path, keep_source=False)  # takes the lock; not committed yet
            # a would-be concurrent scan (separate connection) cannot take the same lock
            with Session() as other:
                held = other.execute(text("SELECT pg_try_advisory_xact_lock(:ns, :sid)"),
                                     {"ns": SOURCE_OP_LOCK_NS, "sid": sid}).scalar()
                assert held is False, "concurrent scan should block while purge holds the lock"
                other.rollback()
            deleter.commit()  # releases the lock; source delete succeeds (no FK violation)

        with Session() as after:
            assert after.get(Source, sid) is None
            free = after.execute(text("SELECT pg_try_advisory_xact_lock(:ns, :sid)"),
                                 {"ns": SOURCE_OP_LOCK_NS, "sid": sid}).scalar()
            assert free is True, "lock must be released once purge's transaction commits"
            after.rollback()
    finally:
        Base.metadata.drop_all(eng)
        eng.dispose()
