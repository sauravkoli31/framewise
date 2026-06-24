"""run_forever periodic-maintenance wiring (C1 + C2).

The worker loop runs several best-effort periodic sweeps between job ticks:
  - q.reclaim_orphans       (re-queue dead-worker jobs)
  - source_ops.reclaim_stale_ops  (C2: unwedge a crashed source op)
  - reference reapers       (prune abandoned uploads)
  - sweep_orphan_artifacts  (C1: reclaim orphaned artifact files on disk)

These tests drive ONE iteration of run_forever (a monkeypatched worker_tick raises
a sentinel to break the otherwise-infinite loop AFTER the periodic blocks ran) with
the relevant interval set to 0 so the block fires on the first pass, and assert the
maintenance call actually happened via the loop path.
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

import framewise.worker.loop as loop
from framewise.contracts.enums import JobType
from framewise.db.models import Base, Job, Source
from framewise.db.session import make_engine, make_session_factory
from framewise.jobs import queue as q


class _StopLoop(Exception):
    """Sentinel raised by the patched worker_tick to break run_forever after one
    pass through the periodic maintenance blocks."""


def _engine(tmp_db_url):
    eng = make_engine(tmp_db_url)
    Base.metadata.create_all(eng)
    return eng


def _run_one_pass(monkeypatch, eng, **kwargs):
    """Run run_forever for exactly one iteration: worker_tick is patched to raise
    _StopLoop, so the loop body's periodic blocks execute, then the loop unwinds."""
    def _tick(*_a, **_k):
        raise _StopLoop

    monkeypatch.setattr(loop, "worker_tick", _tick)
    with pytest.raises(_StopLoop):
        loop.run_forever(eng, worker_id="w1", **kwargs)


# --- C1: the GC sweeper is invoked by the loop -------------------------------

def test_run_forever_invokes_gc_sweep(monkeypatch, tmp_db_url, tmp_path):
    """run_forever calls sweep_orphan_artifacts on its gc_interval cadence."""
    eng = _engine(tmp_db_url)
    called = {"n": 0, "data_dir": None}

    def _fake_sweep(session, data_dir, **kw):
        called["n"] += 1
        called["data_dir"] = data_dir
        return {"kind": None, "unlinked": 0, "examined": 0}

    # run_forever imports sweep_orphan_artifacts from the module inside the fn body,
    # so patch it at its definition site.
    monkeypatch.setattr("framewise.sources.artifact_gc.sweep_orphan_artifacts",
                        _fake_sweep)

    _run_one_pass(monkeypatch, eng, gc_interval=0.0)
    assert called["n"] == 1, "GC sweep was never invoked by the loop"


def test_run_forever_gc_sweep_failure_does_not_crash_loop(monkeypatch, tmp_db_url):
    """A raising GC sweep must not propagate out of the loop (best-effort guard);
    the loop continues to the worker_tick (which then raises our sentinel)."""
    eng = _engine(tmp_db_url)

    def _boom(*_a, **_k):
        raise RuntimeError("gc exploded")

    monkeypatch.setattr("framewise.sources.artifact_gc.sweep_orphan_artifacts", _boom)
    # If the guard were missing, run_forever would raise RuntimeError, not _StopLoop.
    _run_one_pass(monkeypatch, eng, gc_interval=0.0)


# --- C2: stale source ops are reclaimed by the loop --------------------------

def test_run_forever_reclaims_stale_source_op(monkeypatch, tmp_db_url):
    """A SCANNING source with an expired lease and no live job is reset to IDLE via
    the loop's periodic source-op reclaim (mirrors q.reclaim_orphans)."""
    eng = _engine(tmp_db_url)
    Session = make_session_factory(eng)
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    with Session() as s:
        dead = Job(type=JobType.SCAN_SOURCE.value, payload="{}", status="failed")
        s.add(dead)
        s.flush()
        src = Source(label="t", root_path="/t", status="scanning",
                     op_worker_id="oldworker", op_job_id=dead.id)
        s.add(src)
        s.flush()
        sid = src.id
        s.execute(text("UPDATE sources SET op_lease_until=:l WHERE id=:i"),
                  {"l": past, "i": sid})
        s.commit()

    _run_one_pass(monkeypatch, eng, reclaim_interval=0.0)

    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == "idle", "stale SCANNING op was not reclaimed by the loop"
        assert got.op_worker_id is None
        assert got.op_lease_until is None
        assert got.op_job_id is None


def test_run_forever_stale_op_reclaim_failure_does_not_crash_loop(
        monkeypatch, tmp_db_url):
    """A raising reclaim_stale_ops must not propagate out of the loop."""
    eng = _engine(tmp_db_url)

    def _boom(*_a, **_k):
        raise RuntimeError("reclaim exploded")

    monkeypatch.setattr("framewise.sources.source_ops.reclaim_stale_ops", _boom)
    _run_one_pass(monkeypatch, eng, reclaim_interval=0.0)
