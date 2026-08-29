"""Stale-op reclaim + force-clear tests (§P1.1 stale-op reclaim).

`reclaim_stale_ops` mirrors `queue.reclaim_orphans`: a non-idle source whose lease
expired AND whose op_job_id is not a live (running/queued) job is reset to a
resumable state. SCANNING/DELETING -> IDLE (fully cleared); REBUILD_* keep their
state but drop the owner/lease so the orchestrator can re-claim and resume.
"""
import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from framewise.db.models import Base, Job, Source
from framewise.db.session import make_engine, make_session_factory
from framewise.sources.source_ops import force_clear, reclaim_stale_ops

PG = os.environ.get("FRAMEWISE_TEST_DATABASE_URL")

# In production the ONLY writer of op_lease_until is try_transition, which stores
# `(now+lease).isoformat()` (tz-aware, "T"-separated, "+00:00"). reclaim compares
# against `:now` written the same way, so the fixtures store leases via the same
# isoformat() path (a raw datetime column write would use a different string
# format and not reflect production). None = "never leased".
NOW = datetime(2026, 6, 20, 12, 0, 0, tzinfo=timezone.utc)
PAST = NOW - timedelta(minutes=5)    # expired lease
FUTURE = NOW + timedelta(minutes=5)  # still-valid lease


def _setup(url):
    eng = make_engine(url)
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def _mk_source(s, *, status, worker="w1", lease, job_id):
    src = Source(label="t", root_path="/t", status=status, op_worker_id=worker,
                 op_job_id=job_id)
    s.add(src)
    s.flush()
    # Write the lease exactly as try_transition does (isoformat string) so the
    # reclaim comparison is exercised against the real stored format.
    s.execute(text("UPDATE sources SET op_lease_until=:l WHERE id=:i"),
              {"l": lease.isoformat() if lease is not None else None, "i": src.id})
    return src.id


def _mk_job(s, *, status):
    j = Job(type="rebuild_source", payload="{}", status=status)
    s.add(j)
    s.flush()
    return j.id


# (a) SCANNING + expired lease + no live job -> reclaimed to IDLE.
def test_scanning_expired_no_live_job_reset_to_idle(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        jid = _mk_job(s, status="failed")  # dead job
        sid = _mk_source(s, status="scanning", lease=PAST, job_id=jid)
        s.commit()
    with Session() as s:
        n = reclaim_stale_ops(s, now=NOW)
        s.commit()
    assert n == 1
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == "idle"
        assert got.op_worker_id is None
        assert got.op_lease_until is None
        assert got.op_job_id is None


# (b) REBUILD_PURGING + expired lease + dead job -> op cleared, status kept.
def test_rebuild_purging_expired_dead_job_clears_owner_keeps_state(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        jid = _mk_job(s, status="done")  # not live
        sid = _mk_source(s, status="rebuild_purging", lease=PAST, job_id=jid)
        s.commit()
    with Session() as s:
        n = reclaim_stale_ops(s, now=NOW)
        s.commit()
    assert n == 1
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == "rebuild_purging"      # state preserved for resume
        assert got.op_worker_id is None             # owner/lease dropped
        assert got.op_lease_until is None


def test_rebuild_rescanning_expired_dead_job_clears_owner_keeps_state(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        jid = _mk_job(s, status="failed")
        sid = _mk_source(s, status="rebuild_rescanning", lease=PAST, job_id=jid)
        s.commit()
    with Session() as s:
        reclaim_stale_ops(s, now=NOW); s.commit()
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == "rebuild_rescanning"
        assert got.op_worker_id is None


# (c) non-idle source with a still-running op_job_id is NOT reclaimed.
def test_running_job_not_reclaimed(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        jid = _mk_job(s, status="running")  # live
        sid = _mk_source(s, status="rebuild_purging", lease=PAST, job_id=jid)
        s.commit()
    with Session() as s:
        n = reclaim_stale_ops(s, now=NOW); s.commit()
    assert n == 0
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == "rebuild_purging"
        assert got.op_worker_id == "w1"


def test_queued_job_not_reclaimed(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        jid = _mk_job(s, status="queued")  # live (will be picked up)
        sid = _mk_source(s, status="scanning", lease=PAST, job_id=jid)
        s.commit()
    with Session() as s:
        n = reclaim_stale_ops(s, now=NOW); s.commit()
    assert n == 0
    with Session() as s:
        assert s.get(Source, sid).status == "scanning"


# (d) non-idle source with a future lease is NOT reclaimed (job dead but lease ok).
def test_future_lease_not_reclaimed(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        jid = _mk_job(s, status="failed")
        sid = _mk_source(s, status="rebuild_purging", lease=FUTURE, job_id=jid)
        s.commit()
    with Session() as s:
        n = reclaim_stale_ops(s, now=NOW); s.commit()
    assert n == 0
    with Session() as s:
        assert s.get(Source, sid).op_worker_id == "w1"


def test_idle_source_never_reclaimed(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        # idle with stale fields somehow set — must be ignored (only non-idle).
        _mk_source(s, status="idle", lease=PAST, job_id=None)
        s.commit()
    with Session() as s:
        assert reclaim_stale_ops(s, now=NOW) == 0
        s.commit()


def test_null_lease_treated_as_expired(tmp_db_url):
    # A non-idle source whose lease was never set / nulled by a prior reclaim,
    # with no live job, is reclaimable (mirrors queue.reclaim_orphans NULL-lease).
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        sid = _mk_source(s, status="scanning", lease=None, job_id=None)
        s.commit()
    with Session() as s:
        n = reclaim_stale_ops(s, now=NOW); s.commit()
    assert n == 1
    with Session() as s:
        assert s.get(Source, sid).status == "idle"


# (e) force_clear resets regardless of lease / live job.
def test_force_clear_resets_unconditionally(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        jid = _mk_job(s, status="running")  # even a live job
        sid = _mk_source(s, status="rebuild_purging", lease=FUTURE, job_id=jid)
        s.commit()
    with Session() as s:
        force_clear(s, sid)
        s.commit()
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == "idle"
        assert got.op_worker_id is None
        assert got.op_lease_until is None
        assert got.op_job_id is None


def test_reclaim_counts_multiple(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        d1 = _mk_job(s, status="failed")
        d2 = _mk_job(s, status="done")
        live = _mk_job(s, status="running")
        _mk_source(s, status="scanning", lease=PAST, job_id=d1)            # reclaim
        _mk_source(s, status="rebuild_purging", lease=PAST, job_id=d2)     # reclaim
        _mk_source(s, status="deleting", lease=PAST, job_id=live)          # keep (live)
        _mk_source(s, status="rebuild_rescanning", lease=FUTURE, job_id=d2)  # keep (lease)
        s.commit()
    with Session() as s:
        assert reclaim_stale_ops(s, now=NOW) == 2
        s.commit()


@pytest.mark.skipif(not PG, reason="no FRAMEWISE_TEST_DATABASE_URL (Postgres)")
def test_reclaim_stale_ops_pg():
    """On real Postgres, verify the raw-SQL timestamp/param comparison in
    reclaim_stale_ops works correctly:
    - a non-idle source with an EXPIRED lease and no live job IS reclaimed,
    - a non-idle source protected by a live (queued) job is NOT reclaimed.

    This guards against Postgres being stricter than legacy database about the isoformat
    string comparison (lexical "<" on the UTC "+00:00" strings must equal
    chronological ordering on PG as on legacy database).
    """
    eng = make_engine(PG)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    try:
        with Session() as s:
            # Source 1: expired lease, dead job — SHOULD be reclaimed.
            dead_job_id = _mk_job(s, status="failed")
            expired_src_id = _mk_source(
                s, status="scanning", lease=PAST, job_id=dead_job_id
            )
            # Source 2: expired lease, but job is live (queued) — must NOT be reclaimed.
            live_job_id = _mk_job(s, status="queued")
            protected_src_id = _mk_source(
                s, status="rebuild_purging", lease=PAST, job_id=live_job_id
            )
            s.commit()

        with Session() as s:
            n = reclaim_stale_ops(s, now=NOW)
            s.commit()

        assert n == 1, f"expected exactly 1 reclaim, got {n}"

        with Session() as s:
            expired_src = s.get(Source, expired_src_id)
            assert expired_src.status == "idle"
            assert expired_src.op_worker_id is None
            assert expired_src.op_lease_until is None

            protected_src = s.get(Source, protected_src_id)
            assert protected_src.status == "rebuild_purging"   # untouched
            assert protected_src.op_worker_id == "w1"
    finally:
        Base.metadata.drop_all(eng)
        eng.dispose()
