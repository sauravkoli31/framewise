"""Compare-and-swap executor tests for source_ops (§P1.1 CAS executor).

Covers the guarded UPDATE (try_transition), the claim/release convenience
helpers, and the cross-process race: of two concurrent initial claims for the
same source, EXACTLY ONE wins. The race is exercised on SQLite (serialized
single-writer) here; the same atomic UPDATE is what makes it correct on Postgres.
"""
import os
import threading
from datetime import datetime, timedelta, timezone

import pytest

from framewise.db.models import Base, Source
from framewise.db.session import make_engine, make_session_factory
from framewise.sources.source_ops import (
    SourceEvent,
    SourceState,
    claim,
    current_op,
    release_to_idle,
    try_transition,
)

PG = os.environ.get("FRAMEWISE_TEST_DATABASE_URL")


def _setup(url):
    eng = make_engine(url)
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="t", root_path="/t")
        s.add(src)
        s.commit()
        sid = src.id
    return eng, Session, sid


# --- (a) initial claim + second claim while busy -----------------------------

def test_initial_claim_wins_and_sets_op_fields(tmp_db_url):
    eng, Session, sid = _setup(tmp_db_url)
    now = datetime(2026, 6, 20, 12, 0, 0, tzinfo=timezone.utc)
    with Session() as s:
        ok = try_transition(s, sid, SourceState.IDLE, SourceState.REBUILD_PURGING,
                            worker_id="w1", job_id=99, lease_seconds=60, now=now)
        s.commit()
    assert ok is True
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == "rebuild_purging"
        assert got.op_worker_id == "w1"
        assert got.op_job_id == 99
        assert got.op_lease_until is not None


def test_second_claim_while_busy_loses_and_leaves_state(tmp_db_url):
    eng, Session, sid = _setup(tmp_db_url)
    with Session() as s:
        assert try_transition(s, sid, SourceState.IDLE, SourceState.REBUILD_PURGING,
                              worker_id="w1", job_id=1, lease_seconds=60) is True
        s.commit()
    # A different op trying to claim the (now busy) source must fail and not mutate.
    with Session() as s:
        lost = try_transition(s, sid, SourceState.IDLE, SourceState.SCANNING,
                              worker_id="w2", job_id=2, lease_seconds=60)
        s.commit()
    assert lost is False
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == "rebuild_purging"   # unchanged
        assert got.op_worker_id == "w1"
        assert got.op_job_id == 1


# --- (b) own-or-unowned lease renewal ---------------------------------------

def test_same_worker_can_renew_self_transition(tmp_db_url):
    eng, Session, sid = _setup(tmp_db_url)
    t0 = datetime(2026, 6, 20, 12, 0, 0, tzinfo=timezone.utc)
    with Session() as s:
        try_transition(s, sid, SourceState.IDLE, SourceState.REBUILD_PURGING,
                       worker_id="w1", job_id=1, lease_seconds=60, now=t0)
        s.commit()
    t1 = t0 + timedelta(seconds=30)
    with Session() as s:
        renewed = try_transition(s, sid, SourceState.REBUILD_PURGING,
                                 SourceState.REBUILD_PURGING, worker_id="w1",
                                 job_id=1, lease_seconds=60, now=t1)
        s.commit()
    assert renewed is True
    with Session() as s:
        got = s.get(Source, sid)
        assert got.op_lease_until is not None  # lease moved forward; still w1


def test_different_worker_cannot_take_owned_op(tmp_db_url):
    eng, Session, sid = _setup(tmp_db_url)
    with Session() as s:
        try_transition(s, sid, SourceState.IDLE, SourceState.REBUILD_PURGING,
                       worker_id="w1", job_id=1, lease_seconds=60)
        s.commit()
    with Session() as s:
        stolen = try_transition(s, sid, SourceState.REBUILD_PURGING,
                                SourceState.REBUILD_PURGING, worker_id="w2",
                                job_id=1, lease_seconds=60)
        s.commit()
    assert stolen is False
    with Session() as s:
        assert s.get(Source, sid).op_worker_id == "w1"


# --- (c) release_to_idle -----------------------------------------------------

def test_release_by_owner_nulls_op_fields(tmp_db_url):
    eng, Session, sid = _setup(tmp_db_url)
    with Session() as s:
        try_transition(s, sid, SourceState.IDLE, SourceState.SCANNING,
                       worker_id="w1", job_id=5, lease_seconds=60)
        s.commit()
    with Session() as s:
        ok = release_to_idle(s, sid, worker_id="w1")
        s.commit()
    assert ok is True
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == "idle"
        assert got.op_worker_id is None
        assert got.op_lease_until is None
        assert got.op_job_id is None


def test_release_by_non_owner_fails(tmp_db_url):
    eng, Session, sid = _setup(tmp_db_url)
    with Session() as s:
        try_transition(s, sid, SourceState.IDLE, SourceState.SCANNING,
                       worker_id="w1", job_id=5, lease_seconds=60)
        s.commit()
    with Session() as s:
        ok = release_to_idle(s, sid, worker_id="intruder")
        s.commit()
    assert ok is False
    with Session() as s:
        assert s.get(Source, sid).status == "scanning"


# --- claim / current_op convenience -----------------------------------------

def test_claim_helper_initial_and_busy(tmp_db_url):
    eng, Session, sid = _setup(tmp_db_url)
    with Session() as s:
        assert claim(s, sid, SourceEvent.REBUILD, worker_id="w1", job_id=7,
                     lease_seconds=60) is True
        s.commit()
    with Session() as s:
        # busy: a second initial claim coalesces (False)
        assert claim(s, sid, SourceEvent.SCAN, worker_id="w2", job_id=8,
                     lease_seconds=60) is False
        s.commit()
    with Session() as s:
        state, job_id = current_op(s, sid)
        assert state == SourceState.REBUILD_PURGING
        assert job_id == 7


def test_claim_rejects_event_with_no_legal_transition_from_idle(tmp_db_url):
    eng, Session, sid = _setup(tmp_db_url)
    with Session() as s:
        # RELEASE has no IDLE-> mapping; claim must refuse (False), not crash.
        assert claim(s, sid, SourceEvent.RELEASE, worker_id="w1", job_id=1,
                     lease_seconds=60) is False
        s.commit()
    with Session() as s:
        assert s.get(Source, sid).status == "idle"


# --- (d) concurrency: exactly one initial claim wins -------------------------

def test_concurrent_initial_claims_exactly_one_wins_sqlite(tmp_db_url):
    """Two threads, two sessions, both attempt IDLE->REBUILD_PURGING on the same
    source and COMMIT. Exactly one returns True. On SQLite the single-writer lock
    serializes the two UPDATEs; the guard (status=:expected) makes the loser's
    UPDATE match zero rows."""
    eng, Session, sid = _setup(tmp_db_url)
    results: list[bool] = []
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    def attempt(worker: str, job: int):
        barrier.wait()
        with Session() as s:
            won = try_transition(s, sid, SourceState.IDLE,
                                 SourceState.REBUILD_PURGING, worker_id=worker,
                                 job_id=job, lease_seconds=60)
            s.commit()
        with lock:
            results.append(won)

    t1 = threading.Thread(target=attempt, args=("w1", 1))
    t2 = threading.Thread(target=attempt, args=("w2", 2))
    t1.start(); t2.start(); t1.join(); t2.join()

    assert sorted(results) == [False, True], f"expected exactly one winner, got {results}"
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == "rebuild_purging"
        assert got.op_worker_id in ("w1", "w2")
    eng.dispose()


@pytest.mark.skipif(not PG, reason="no FRAMEWISE_TEST_DATABASE_URL (Postgres)")
def test_concurrent_initial_claims_exactly_one_wins_pg():
    """The same race on real Postgres: the atomic guarded UPDATE (no advisory
    lock) is what makes exactly one of two concurrent claims win."""
    eng = make_engine(PG)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    try:
        with Session() as s:
            src = Source(label="t", root_path="/t"); s.add(src); s.commit(); sid = src.id

        results: list[bool] = []
        lock = threading.Lock()
        barrier = threading.Barrier(2)

        def attempt(worker: str, job: int):
            barrier.wait()
            with Session() as s:
                won = try_transition(s, sid, SourceState.IDLE,
                                     SourceState.REBUILD_PURGING, worker_id=worker,
                                     job_id=job, lease_seconds=60)
                s.commit()
            with lock:
                results.append(won)

        t1 = threading.Thread(target=attempt, args=("w1", 1))
        t2 = threading.Thread(target=attempt, args=("w2", 2))
        t1.start(); t2.start(); t1.join(); t2.join()

        assert sorted(results) == [False, True], f"got {results}"
        with Session() as s:
            assert s.get(Source, sid).status == "rebuild_purging"
    finally:
        Base.metadata.drop_all(eng)
        eng.dispose()


def test_try_transition_unknown_source_returns_false(tmp_db_url):
    eng, Session, sid = _setup(tmp_db_url)
    with Session() as s:
        assert try_transition(s, 999999, SourceState.IDLE,
                              SourceState.SCANNING, worker_id="w1", job_id=1,
                              lease_seconds=60) is False
        s.commit()
