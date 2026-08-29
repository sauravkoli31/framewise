import os
"""Resume-by-state tests for the async rebuild orchestrator (§P1.2, Task 9).

The handler is lease-fenced and crash-resumable: it dispatches purely on the
persisted ``Source.status`` (via ``source_ops.current_op``), re-asserts ownership
+ renews its lease at every commit, and re-enqueues itself so each claim stays
short (well under the lease). No real ML is involved — we seed derived rows and
drive the handler tick-by-tick.

Covered:
  (a) REBUILD_PURGING tick purges a bounded slice and stays claimed by this
      worker; when the source has no derived rows left it transitions to
      REBUILD_RESCANNING, resets videos to PENDING, and enqueues SCAN_SOURCE +
      re-enqueues itself.
  (b) REBUILD_RESCANNING tick with all videos READY -> release_to_idle.
  (c) a tick that LOSES ownership (another worker stole the op) ABORTS without
      deleting any derived rows.
  (d) resume after a simulated crash mid-purge completes (resume-by-state).
"""
import json

from sqlalchemy import func, select

from framewise.contracts.enums import JobType, VideoStatus
from framewise.db.models import (
    Base, DetectionFrame, Face, Job, PreviewFrame, Source, Video,
)
from framewise.db.session import make_engine, make_session_factory
from framewise.jobs import queue as q
from framewise.sources import source_ops
from framewise.sources.rebuild_handler import REBUILD_TICK_PRIORITY, rebuild_source


def _session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def _seed_purging(s, *, worker_id, job_id, n_videos=2, frames_per=3):
    """A source already claimed in REBUILD_PURGING by `worker_id`, with derived
    rows (videos + detection frames + faces). Returns the source id."""
    src = Source(label="A", root_path="/a")
    s.add(src)
    s.flush()
    for vi in range(n_videos):
        v = Video(source_id=src.id, abs_path=f"/a/{vi}", content_hash=f"h{vi}",
                  filename=f"{vi}.mp4", status=VideoStatus.READY.value,
                  thumbnail_sha=f"{vi:064d}")
        s.add(v)
        s.flush()
        for fi in range(frames_per):
            fr = DetectionFrame(video_id=v.id, ts_seconds=fi,
                                image_sha=f"{vi}{fi}".ljust(64, "0"))
            s.add(fr)
            s.flush()
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                       det_score=0.9, crop_sha=f"c{vi}{fi}".ljust(64, "0"),
                       quality_flags=0, aligned=True))
            s.add(PreviewFrame(video_id=v.id, ts_seconds=fi,
                               image_sha=f"p{vi}{fi}".ljust(64, "0")))
    # claim it for this worker in REBUILD_PURGING
    assert source_ops.try_transition(
        s, src.id, source_ops.SourceState.IDLE,
        source_ops.SourceState.REBUILD_PURGING,
        worker_id=worker_id, job_id=job_id, lease_seconds=600)
    s.commit()
    return src.id


def _ctx(conn, *, worker_id, job_id):
    return {"conn": conn, "job_id": job_id, "worker_id": worker_id, "video_id": None}


def _count(eng, model) -> int:
    with make_session_factory(eng)() as s:
        return s.scalar(select(func.count()).select_from(model))


# --- (a) purge tick + terminal transition -----------------------------------

def test_purging_tick_purges_slice_and_stays_claimed(tmp_path):
    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_purging(s, worker_id="w1", job_id=1)
    before = _count(eng, Face) + _count(eng, DetectionFrame) + _count(eng, Video)
    assert before > 0
    with eng.connect() as conn:
        rebuild_source({"source_id": sid, "mode": "rescan"},
                       _ctx(conn, worker_id="w1", job_id=1))
    # still claimed by w1, still in a rebuild state (didn't escape to another worker)
    with Session() as s:
        st, _ = source_ops.current_op(s, sid)
        assert st in (source_ops.SourceState.REBUILD_PURGING,
                      source_ops.SourceState.REBUILD_RESCANNING)
        assert s.get(Source, sid).op_worker_id == "w1"


def test_purging_to_rescanning_when_empty(tmp_path):
    """Driving the handler until the purge drains: it transitions to
    REBUILD_RESCANNING, resets the source's videos to PENDING, enqueues
    SCAN_SOURCE, and re-enqueues itself."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_purging(s, worker_id="w1", job_id=1)
    # tick until no longer purging (bounded; each tick is short + re-enqueues)
    for _ in range(50):
        with Session() as s:
            st, _ = source_ops.current_op(s, sid)
        if st != source_ops.SourceState.REBUILD_PURGING:
            break
        with eng.connect() as conn:
            rebuild_source({"source_id": sid, "mode": "rescan"},
                           _ctx(conn, worker_id="w1", job_id=1))
    with Session() as s:
        st, _ = source_ops.current_op(s, sid)
        assert st == source_ops.SourceState.REBUILD_RESCANNING
        # derived rows are gone, the Source row remains
        assert s.get(Source, sid) is not None
        # videos were reset to PENDING (they get re-discovered/processed by scan)
        vids = list(s.scalars(select(Video).where(Video.source_id == sid)))
        # purge deletes Video rows entirely; any that remain must be PENDING
        assert all(v.status == VideoStatus.PENDING.value for v in vids)
        # SCAN_SOURCE enqueued for the source
        scan = list(s.scalars(
            select(Job).where(Job.type == JobType.SCAN_SOURCE.value)))
        assert len(scan) == 1
        assert json.loads(scan[0].payload)["source_id"] == sid
        # the orchestrator re-enqueued itself to continue (rescanning poll)
        reb = list(s.scalars(
            select(Job).where(Job.type == JobType.REBUILD_SOURCE.value,
                              Job.status == "queued")))
        assert len(reb) >= 1
    assert _count(eng, Face) == 0 and _count(eng, DetectionFrame) == 0


# --- (b) rescanning -> idle when all videos READY ---------------------------

def test_rescanning_releases_when_all_ready(tmp_path):
    eng, Session = _session(tmp_path)
    with Session() as s:
        src = Source(label="A", root_path="/a")
        s.add(src)
        s.flush()
        s.add(Video(source_id=src.id, abs_path="/a/1", content_hash="h1",
                    filename="1.mp4", status=VideoStatus.READY.value))
        s.add(Video(source_id=src.id, abs_path="/a/2", content_hash="h2",
                    filename="2.mp4", status=VideoStatus.READY.value))
        s.flush()
        assert source_ops.try_transition(
            s, src.id, source_ops.SourceState.IDLE,
            source_ops.SourceState.REBUILD_RESCANNING,
            worker_id="w1", job_id=7, lease_seconds=600)
        s.commit()
        sid = src.id
    with eng.connect() as conn:
        rebuild_source({"source_id": sid, "mode": "rescan"},
                       _ctx(conn, worker_id="w1", job_id=7))
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == source_ops.SourceState.IDLE.value
        assert got.op_worker_id is None and got.op_job_id is None


def test_rescanning_re_enqueues_while_videos_pending(tmp_path):
    eng, Session = _session(tmp_path)
    with Session() as s:
        src = Source(label="A", root_path="/a")
        s.add(src)
        s.flush()
        s.add(Video(source_id=src.id, abs_path="/a/1", content_hash="h1",
                    filename="1.mp4", status=VideoStatus.DETECTING.value))
        s.flush()
        assert source_ops.try_transition(
            s, src.id, source_ops.SourceState.IDLE,
            source_ops.SourceState.REBUILD_RESCANNING,
            worker_id="w1", job_id=7, lease_seconds=600)
        s.commit()
        sid = src.id
    with eng.connect() as conn:
        rebuild_source({"source_id": sid, "mode": "rescan"},
                       _ctx(conn, worker_id="w1", job_id=7))
    with Session() as s:
        # not done -> still rescanning, re-enqueued itself (bounded poll)
        assert s.get(Source, sid).status == \
            source_ops.SourceState.REBUILD_RESCANNING.value
        reb = list(s.scalars(
            select(Job).where(Job.type == JobType.REBUILD_SOURCE.value,
                              Job.status == "queued")))
        assert len(reb) == 1
        # the re-enqueued continuation carries a future next_poll_at so the NEXT
        # tick backs off instead of busy-spinning (C2).
        payload = json.loads(reb[0].payload)
        assert "next_poll_at" in payload


# --- (C2) rescan poll backs off — no busy-spin within the poll interval ------

def _seed_rescanning_one_pending(s, *, worker_id="w1", job_id=7):
    src = Source(label="A", root_path="/a")
    s.add(src)
    s.flush()
    s.add(Video(source_id=src.id, abs_path="/a/1", content_hash="h1",
                filename="1.mp4", status=VideoStatus.DETECTING.value))
    s.flush()
    assert source_ops.try_transition(
        s, src.id, source_ops.SourceState.IDLE,
        source_ops.SourceState.REBUILD_RESCANNING,
        worker_id=worker_id, job_id=job_id, lease_seconds=600)
    s.commit()
    return src.id


def test_rescan_tick_backs_off_within_poll_interval(tmp_path, monkeypatch):
    """A rescanning tick called AGAIN within the poll interval (the inbound payload's
    ``next_poll_at`` is still in the future) must NOT do the videos-ready poll churn —
    it backs off (sleeps the remaining interval) so a stalled rescan re-enqueues at
    most ~once per interval instead of hammering the DB many times/second (C2)."""
    import framewise.sources.rebuild_handler as rh
    from datetime import datetime, timezone

    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_rescanning_one_pending(s)

    # Freeze time and capture sleeps so the test is deterministic.
    base = datetime(2030, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(rh, "_now", lambda: base)
    slept = []
    monkeypatch.setattr(rh, "_sleep", lambda secs: slept.append(secs))

    # First tick: no next_poll_at -> polls, re-enqueues with a fresh deadline.
    with eng.connect() as conn:
        rebuild_source({"source_id": sid, "mode": "rescan"},
                       _ctx(conn, worker_id="w1", job_id=7))
    with Session() as s:
        reb = list(s.scalars(
            select(Job).where(Job.type == JobType.REBUILD_SOURCE.value,
                              Job.status == "queued")))
        assert len(reb) == 1
        cont = json.loads(reb[0].payload)
        assert "next_poll_at" in cont
        # consume the queued continuation so the next enqueue isn't coalesced away
        s.execute(Job.__table__.delete().where(Job.id == reb[0].id))
        s.commit()
    assert slept == [], "first poll should not back off (no prior deadline)"

    # Second tick WITHIN the interval (now still == base, deadline in future):
    # must back off (sleep) and NOT poll-churn.
    with eng.connect() as conn:
        rebuild_source(cont, _ctx(conn, worker_id="w1", job_id=7))
    assert slept and slept[0] > 0, "a too-soon tick must back off (sleep), not spin"
    # it re-enqueued the SAME deadline (carried forward), not a brand-new poll.
    with Session() as s:
        reb = list(s.scalars(
            select(Job).where(Job.type == JobType.REBUILD_SOURCE.value,
                              Job.status == "queued")))
        assert len(reb) == 1
        assert json.loads(reb[0].payload)["next_poll_at"] == cont["next_poll_at"]


def test_rescan_tick_polls_again_after_interval_elapses(tmp_path, monkeypatch):
    """Once the poll interval has elapsed (now >= the inbound next_poll_at), the
    tick polls normally (no back-off sleep) and stamps a FRESH deadline."""
    import framewise.sources.rebuild_handler as rh
    from datetime import datetime, timedelta, timezone

    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_rescanning_one_pending(s)

    base = datetime(2030, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(rh, "_now", lambda: base)
    slept = []
    monkeypatch.setattr(rh, "_sleep", lambda secs: slept.append(secs))

    # Inbound deadline already in the PAST relative to `now` -> poll now.
    past = (base - timedelta(seconds=1)).isoformat()
    with eng.connect() as conn:
        rebuild_source({"source_id": sid, "mode": "rescan", "next_poll_at": past},
                       _ctx(conn, worker_id="w1", job_id=7))
    assert slept == [], "an elapsed-interval tick should poll, not back off"
    with Session() as s:
        reb = list(s.scalars(
            select(Job).where(Job.type == JobType.REBUILD_SOURCE.value,
                              Job.status == "queued")))
        assert len(reb) == 1
        fresh = json.loads(reb[0].payload)["next_poll_at"]
        assert fresh != past and fresh > past, "must stamp a fresh future deadline"


# --- (C1) rescanning releases on TERMINAL (READY+FAILED), not only READY -----

def _seed_rescanning(s, *, video_specs, worker_id="w1", job_id=7):
    """A source claimed in REBUILD_RESCANNING with videos described by
    ``video_specs`` (a list of (status, deleted) tuples). Returns the source id."""
    src = Source(label="A", root_path="/a")
    s.add(src)
    s.flush()
    for i, (status, deleted) in enumerate(video_specs):
        s.add(Video(source_id=src.id, abs_path=f"/a/{i}", content_hash=f"h{i}",
                    filename=f"{i}.mp4", status=status, deleted=deleted))
    s.flush()
    assert source_ops.try_transition(
        s, src.id, source_ops.SourceState.IDLE,
        source_ops.SourceState.REBUILD_RESCANNING,
        worker_id=worker_id, job_id=job_id, lease_seconds=600)
    s.commit()
    return src.id


def test_rescanning_releases_when_all_terminal_incl_failed(tmp_path):
    """A source whose videos are all in TERMINAL states (READY or FAILED) must
    release to IDLE — the rebuild is "done, with failures", NOT spinning forever.
    The pipeline marks a bad video FAILED (terminal, never READY), so a release
    predicate that demanded EVERY video be READY would wedge here."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_rescanning(s, video_specs=[
            (VideoStatus.READY.value, False),
            (VideoStatus.FAILED.value, False),
            (VideoStatus.READY.value, False),
        ])
    with eng.connect() as conn:
        rebuild_source({"source_id": sid, "mode": "rescan"},
                       _ctx(conn, worker_id="w1", job_id=7))
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == source_ops.SourceState.IDLE.value, \
            "all-terminal source (READY+FAILED) must release, not spin"
        assert got.op_worker_id is None and got.op_job_id is None
        # did NOT re-enqueue itself (it released)
        reb = list(s.scalars(
            select(Job).where(Job.type == JobType.REBUILD_SOURCE.value,
                              Job.status == "queued")))
        assert reb == []


def test_rescanning_release_ignores_deleted_non_ready_video(tmp_path):
    """A tombstoned (deleted=True) video that never reached a terminal state must
    NOT block the release — it is no longer part of the live library, so a single
    parked-then-deleted video can't wedge the source forever."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_rescanning(s, video_specs=[
            (VideoStatus.READY.value, False),
            (VideoStatus.DETECTING.value, True),  # deleted + non-terminal
        ])
    with eng.connect() as conn:
        rebuild_source({"source_id": sid, "mode": "rescan"},
                       _ctx(conn, worker_id="w1", job_id=7))
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == source_ops.SourceState.IDLE.value, \
            "a deleted non-terminal video must not block the release"


def test_rescanning_does_not_release_when_inflight(tmp_path):
    """A live (non-deleted) video still in-flight (DETECTING/PENDING/etc.) must
    keep the source in REBUILD_RESCANNING (re-enqueue to keep polling)."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_rescanning(s, video_specs=[
            (VideoStatus.READY.value, False),
            (VideoStatus.FAILED.value, False),
            (VideoStatus.DETECTING.value, False),  # live + in-flight
        ])
    with eng.connect() as conn:
        rebuild_source({"source_id": sid, "mode": "rescan"},
                       _ctx(conn, worker_id="w1", job_id=7))
    with Session() as s:
        got = s.get(Source, sid)
        assert got.status == source_ops.SourceState.REBUILD_RESCANNING.value, \
            "an in-flight live video must keep the source rescanning"


# --- (c) lost ownership aborts without deleting -----------------------------

def test_lost_ownership_aborts_without_deleting(tmp_path):
    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_purging(s, worker_id="w1", job_id=1)
        # another worker steals the op (own-or-unowned: re-fence under w2 after
        # nulling the owner — simulate a reclaim+steal)
        s.execute(
            Source.__table__.update().where(Source.id == sid).values(
                op_worker_id="w2"))
        s.commit()
    before = _count(eng, Face) + _count(eng, DetectionFrame) + _count(eng, Video)
    # the rightful-but-stale worker w1 ticks: it must NOT delete anything
    with eng.connect() as conn:
        try:
            rebuild_source({"source_id": sid, "mode": "rescan"},
                           _ctx(conn, worker_id="w1", job_id=1))
        except Exception:
            # abort may surface as an exception (the loop releases the job) — fine
            pass
    after = _count(eng, Face) + _count(eng, DetectionFrame) + _count(eng, Video)
    assert after == before, "lost-ownership tick must not delete derived rows"
    with Session() as s:
        # the op still belongs to w2 (not hijacked back by w1)
        assert s.get(Source, sid).op_worker_id == "w2"


# --- (e) source deleted before a queued rebuild tick runs -> graceful no-op --

def test_rebuild_tick_on_deleted_source_is_noop(tmp_path):
    """A REBUILD_SOURCE tick whose source was deleted before it ran must NO-OP
    gracefully (mirroring scan_source) instead of letting current_op's ValueError
    propagate to a job failure."""
    eng, Session = _session(tmp_path)
    missing_sid = 424242  # never created
    with eng.connect() as conn:
        # must not raise
        rebuild_source({"source_id": missing_sid, "mode": "rescan"},
                       _ctx(conn, worker_id="w1", job_id=1))


def test_rebuild_tick_requires_worker_id(tmp_path):
    """A missing worker_id would write op_worker_id=NULL and make release/own-or-
    unowned guards silently fail -> wedged source. The handler must refuse."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_purging(s, worker_id="w1", job_id=1)
    with eng.connect() as conn:
        try:
            rebuild_source({"source_id": sid, "mode": "rescan"},
                           _ctx(conn, worker_id=None, job_id=1))
        except (ValueError, AssertionError):
            pass  # acceptable: a guard that refuses the None worker_id
        else:
            raise AssertionError("rebuild tick must refuse a None worker_id")


# --- (c2) ownership taken MID-purge aborts within one chunk -----------------

def test_ownership_taken_mid_purge_aborts_within_one_chunk(tmp_path):
    """Per-chunk ownership fence (the load-bearing one): if another worker takes the
    op AFTER the first chunk commits, the orchestrator's per-chunk ``on_chunk``
    re-assert fails and the purge ABORTS within ONE more chunk — the derived row
    count stops advancing instead of draining the whole table under a stale lease.

    We wrap the real purge so that, after the first ``on_chunk`` fires, we steal the
    op (set op_worker_id=w2 on a separate connection) and snapshot the live row
    count. The next ``on_chunk`` must raise ``_OwnershipLost`` (so no further DELETE
    runs); the final row count equals the snapshot taken right after the steal."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        # many faces so a small chunk forces multiple chunks within ONE table
        sid = _seed_purging(s, worker_id="w1", job_id=1, n_videos=2, frames_per=8)

    import framewise.sources.rebuild_handler as rh
    real_purge = rh.purge_source_derived
    # tiny chunk so the face delete spans several chunks (fence fires repeatedly)
    rh.PURGE_CHUNK_SIZE = 1

    def _counts() -> int:
        return _count(eng, Face) + _count(eng, DetectionFrame) + _count(eng, Video)

    state = {"chunks": 0, "count_after_steal": None}

    def _purge_with_steal(session, source_id, **kw):
        caller_on_chunk = kw.get("on_chunk")

        def _wrap_on_chunk():
            state["chunks"] += 1
            if state["chunks"] == 1:
                # Steal the op on a SEPARATE connection (simulate reclaim+steal by
                # another worker) AFTER the first committed chunk.
                with eng.begin() as c2:
                    c2.execute(
                        Source.__table__.update().where(Source.id == source_id)
                        .values(op_worker_id="w2"))
                state["count_after_steal"] = _counts()
            # delegate to the orchestrator's real fence (re-asserts ownership) — on
            # the 2nd call it must now raise because w2 owns the op.
            if caller_on_chunk:
                caller_on_chunk()

        kw["on_chunk"] = _wrap_on_chunk
        return real_purge(session, source_id, **kw)

    rh.purge_source_derived = _purge_with_steal
    try:
        with eng.connect() as conn:
            try:
                rebuild_source({"source_id": sid, "mode": "rescan"},
                               _ctx(conn, worker_id="w1", job_id=1))
            except Exception:
                pass  # _OwnershipLost surfaces — the loop releases the job
    finally:
        rh.purge_source_derived = real_purge
        rh.PURGE_CHUNK_SIZE = 2000

    assert state["count_after_steal"] is not None, "steal never happened"
    # abort-within-one-chunk: row count stopped advancing after the steal.
    assert _counts() == state["count_after_steal"], (
        "purge kept deleting chunks after losing the op "
        f"(after_steal={state['count_after_steal']}, final={_counts()})")
    with Session() as s:
        # the op now belongs to w2 (w1 did not hijack it back)
        assert s.get(Source, sid).op_worker_id == "w2"


# --- (d) resume after a simulated crash mid-purge ---------------------------

def test_resume_after_crash_mid_purge_completes(tmp_path):
    """A first tick that crashes mid-purge leaves a durable, FK-consistent prefix
    (chunks commit as they go). A fresh tick resumes purely from the persisted
    REBUILD_PURGING state and drives the rebuild to REBUILD_RESCANNING."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_purging(s, worker_id="w1", job_id=1, n_videos=3, frames_per=4)

    # First tick crashes part-way: monkeypatch purge to blow up after one chunk.
    import framewise.sources.rebuild_handler as rh
    real_purge = rh.purge_source_derived
    state = {"calls": 0}

    def _crashing_purge(session, source_id, **kw):
        state["calls"] += 1
        # let the real purge make + commit some progress, then crash by injecting
        # a failing on_progress wrapper around the caller's hook.
        hook = kw.get("on_progress")
        fired = {"n": 0}

        def _wrap(result):
            if hook:
                hook(result)
            fired["n"] += 1
            if fired["n"] >= 1:
                raise RuntimeError("simulated crash mid-purge")
        kw["on_progress"] = _wrap
        return real_purge(session, source_id, **kw)

    rh.purge_source_derived = _crashing_purge
    try:
        with eng.connect() as conn:
            try:
                rebuild_source({"source_id": sid, "mode": "rescan"},
                               _ctx(conn, worker_id="w1", job_id=1))
            except RuntimeError:
                pass
    finally:
        rh.purge_source_derived = real_purge

    # State persists as REBUILD_PURGING (crash didn't transition); some progress
    # was committed.
    with Session() as s:
        st, _ = source_ops.current_op(s, sid)
        assert st == source_ops.SourceState.REBUILD_PURGING

    # Resume: drive to completion with the real handler.
    for _ in range(80):
        with Session() as s:
            st, _ = source_ops.current_op(s, sid)
        if st != source_ops.SourceState.REBUILD_PURGING:
            break
        with eng.connect() as conn:
            rebuild_source({"source_id": sid, "mode": "rescan"},
                           _ctx(conn, worker_id="w1", job_id=1))
    with Session() as s:
        st, _ = source_ops.current_op(s, sid)
        assert st == source_ops.SourceState.REBUILD_RESCANNING
    assert _count(eng, Face) == 0 and _count(eng, DetectionFrame) == 0


# --- (f) stage-boundary logs so Activity can show a rebuild (Task 12) --------

def test_stage_boundary_logs_reference_source(tmp_path):
    """Driving a full rebuild emits stage-boundary ``rebuild_source`` job_logs that
    name the source id at each phase (purge -> rescanning -> idle), so the Activity
    feed can surface a rebuild's progress."""
    from sqlalchemy import text

    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_purging(s, worker_id="w1", job_id=1, n_videos=1, frames_per=1)

    def _logs():
        with Session() as s:
            return [m for (m,) in s.execute(text(
                "SELECT message FROM job_logs WHERE kind='rebuild_source' "
                "ORDER BY id")).all()]

    # 1) purge phase: a tick that actually purges logs the purge boundary.
    with eng.connect() as conn:
        rebuild_source({"source_id": sid, "mode": "rescan"},
                       _ctx(conn, worker_id="w1", job_id=1))
    assert any(f"source {sid}" in m and "purging" in m for m in _logs()), \
        "purge stage boundary must be logged with the source id"

    # 2) drive to the rescanning boundary (purge drains).
    for _ in range(50):
        with Session() as s:
            st, _ = source_ops.current_op(s, sid)
        if st != source_ops.SourceState.REBUILD_PURGING:
            break
        with eng.connect() as conn:
            rebuild_source({"source_id": sid, "mode": "rescan"},
                           _ctx(conn, worker_id="w1", job_id=1))
    assert any(f"source {sid}" in m and "rescanning" in m for m in _logs()), \
        "purge-complete -> rescanning boundary must be logged with the source id"

    # 3) all videos READY -> released to idle, logged.
    with Session() as s:
        s.execute(Video.__table__.update().where(Video.source_id == sid)
                  .values(status=VideoStatus.READY.value))
        s.commit()
    # ensure there IS a video so _all_videos_ready isn't the empty-source path
    with Session() as s:
        if s.scalar(select(func.count()).select_from(Video)
                    .where(Video.source_id == sid)) == 0:
            s.add(Video(source_id=sid, abs_path="/a/x", content_hash="hx",
                        filename="x.mp4", status=VideoStatus.READY.value))
            s.commit()
    with eng.connect() as conn:
        rebuild_source({"source_id": sid, "mode": "rescan"},
                       _ctx(conn, worker_id="w1", job_id=1))
    with Session() as s:
        assert s.get(Source, sid).status == source_ops.SourceState.IDLE.value
    assert any(f"source {sid}" in m and ("idle" in m or "complete" in m)
               for m in _logs()), \
        "rebuild-complete -> idle boundary must be logged with the source id"


# --- (g) continuation ticks must not starve the single worker (livelock fix) --

def test_continuation_tick_claims_after_pipeline_jobs(tmp_path):
    """The reproduction: ``claim_next`` orders by (priority, id) with no time
    gating, so a REBUILD continuation queued AHEAD of the pipeline was re-claimed
    perpetually before the very PROBE jobs the rescan waits on — with one worker
    the rebuild livelocked and all other processing starved. A continuation-style
    job at REBUILD_TICK_PRIORITY must lose the claim to a PROBE at 10, even
    though the continuation has the lower (earlier) id."""
    eng, Session = _session(tmp_path)
    assert REBUILD_TICK_PRIORITY >= 100, \
        "continuation ticks must sort after every pipeline job (PROBE=10..DETECT=40)"
    with Session() as s:
        q.enqueue(s, JobType.REBUILD_SOURCE, {"source_id": 1, "mode": "rescan"},
                  priority=REBUILD_TICK_PRIORITY)
        q.enqueue(s, JobType.PROBE, {"video_id": 1}, priority=10)
        s.commit()
    with eng.connect() as conn:
        first = q.claim_next(conn, "w1", 60)
    assert first is not None and first["type"] == JobType.PROBE.value, \
        "the pipeline PROBE must be claimed before the rebuild continuation tick"


def test_rescan_reenqueue_sorts_after_pending_pipeline_work(tmp_path):
    """A rescanning tick re-enqueues its continuation at REBUILD_TICK_PRIORITY, so
    the pending pipeline job (the work that will eventually flip the video
    terminal) is claimed FIRST and the rescan can actually make progress."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_rescanning_one_pending(s)  # one live DETECTING video
        q.enqueue(s, JobType.PROBE, {"video_id": 1}, priority=10)
        s.commit()
    with eng.connect() as conn:
        rebuild_source({"source_id": sid, "mode": "rescan"},
                       _ctx(conn, worker_id="w1", job_id=7))
    with Session() as s:
        reb = list(s.scalars(
            select(Job).where(Job.type == JobType.REBUILD_SOURCE.value,
                              Job.status == "queued")))
        assert len(reb) == 1
        assert reb[0].priority == REBUILD_TICK_PRIORITY
    with eng.connect() as conn:
        first = q.claim_next(conn, "w1", 60)
    assert first is not None and first["type"] == JobType.PROBE.value, \
        "the re-enqueued poll must not outrank the pipeline job it waits on"


def test_rebuild_reaches_next_phase_with_pipeline_jobs_pending(tmp_path):
    """Driving a purge to completion while an unrelated pipeline job sits queued:
    the rebuild still transitions to REBUILD_RESCANNING, and every self-re-enqueued
    continuation sorts after the pipeline. Only the one-shot SCAN_SOURCE kick keeps
    pipeline priority (it is real work, not a poll)."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        sid = _seed_purging(s, worker_id="w1", job_id=1)
        q.enqueue(s, JobType.PROBE, {"video_id": 999}, priority=10)
        s.commit()
    for _ in range(50):
        with Session() as s:
            st, _ = source_ops.current_op(s, sid)
        if st != source_ops.SourceState.REBUILD_PURGING:
            break
        with eng.connect() as conn:
            rebuild_source({"source_id": sid, "mode": "rescan"},
                           _ctx(conn, worker_id="w1", job_id=1))
    with Session() as s:
        st, _ = source_ops.current_op(s, sid)
        assert st == source_ops.SourceState.REBUILD_RESCANNING, \
            "rebuild must reach its next phase with pipeline jobs pending"
        conts = list(s.scalars(
            select(Job).where(Job.type == JobType.REBUILD_SOURCE.value,
                              Job.status == "queued")))
        assert conts, "a continuation must be queued for the rescanning poll"
        assert all(c.priority >= 100 for c in conts), \
            "every self-re-enqueued continuation must sort after the pipeline"
        probe = list(s.scalars(
            select(Job).where(Job.type == JobType.PROBE.value,
                              Job.status == "queued")))
        assert len(probe) == 1, "the pending pipeline job must still be queued"
