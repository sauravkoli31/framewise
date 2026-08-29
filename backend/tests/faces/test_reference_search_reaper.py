import os
"""Reaper for terminal (ready|failed) reference_search rows past the TTL."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from framewise.db.models import Base, ReferenceSearch
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.reference_reaper import SEARCH_RESULT_TTL_DAYS, reap_old_searches


def _setup(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


NOW = datetime(2026, 6, 21, 12, 0, 0, tzinfo=timezone.utc)
OLD = NOW - timedelta(days=30)


def test_reap_old_searches_removes_old_terminal_keeps_recent(tmp_path):
    """Old ready row is reaped; recent ready row is kept."""
    Session = _setup(tmp_path)

    with Session() as s:
        old_ready = ReferenceSearch(
            reference_ids="[]", status="ready", created_at=OLD,
        )
        recent_ready = ReferenceSearch(
            reference_ids="[]", status="ready", created_at=NOW,
        )
        s.add_all([old_ready, recent_ready])
        s.commit()
        old_id, recent_id = old_ready.id, recent_ready.id

    with Session() as s:
        n = reap_old_searches(s, ttl_days=7, now=NOW)
        s.commit()

    assert n == 1

    with Session() as s:
        ids = set(s.scalars(select(ReferenceSearch.id)))
        assert old_id not in ids
        assert recent_id in ids


def test_reap_old_searches_removes_old_failed(tmp_path):
    """Old failed row is also reaped."""
    Session = _setup(tmp_path)

    with Session() as s:
        old_failed = ReferenceSearch(
            reference_ids="[]", status="failed", created_at=OLD,
        )
        s.add(old_failed)
        s.commit()
        old_id = old_failed.id

    with Session() as s:
        n = reap_old_searches(s, ttl_days=7, now=NOW)
        s.commit()

    assert n == 1
    with Session() as s:
        ids = set(s.scalars(select(ReferenceSearch.id)))
        assert old_id not in ids


def test_reap_old_searches_skips_running_and_pending(tmp_path):
    """running and pending rows are never deleted even if older than TTL."""
    Session = _setup(tmp_path)

    with Session() as s:
        old_running = ReferenceSearch(
            reference_ids="[]", status="running", created_at=OLD,
        )
        old_pending = ReferenceSearch(
            reference_ids="[]", status="pending", created_at=OLD,
        )
        s.add_all([old_running, old_pending])
        s.commit()
        running_id = old_running.id
        pending_id = old_pending.id

    with Session() as s:
        n = reap_old_searches(s, ttl_days=7, now=NOW)
        s.commit()

    assert n == 0
    with Session() as s:
        ids = set(s.scalars(select(ReferenceSearch.id)))
        assert running_id in ids
        assert pending_id in ids


def test_reap_old_searches_empty_returns_zero(tmp_path):
    """No rows -> returns 0 without error."""
    Session = _setup(tmp_path)
    with Session() as s:
        assert reap_old_searches(s, ttl_days=7, now=NOW) == 0


def test_search_result_ttl_days_constant():
    """Module constant is set to 7."""
    assert SEARCH_RESULT_TTL_DAYS == 7
