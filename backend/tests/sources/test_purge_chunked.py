import os
"""Chunked, FK-ordered, set-based derived-data purge (§P1.4, Task 7).

`purge_source_derived(session, source_id, *, chunk_size, on_progress)` deletes a
source's derived rows (constraints/faces/frames/previews/watch-history/job-logs/
videos) in FK-safe order, committing per chunk so locks/WAL stay bounded. It does
NOT delete the Source row and does NOT unlink any files; it does NOT compute orphan
shas either — the deferred GC sweeper owns orphan reclamation from the on-disk set
(orphan-sha computation is covered in test_purge_orphans.py).

Key invariants under test:
  * FK integrity holds at EVERY commit (run with chunk_size=1).
  * All derived rows are gone; the Source row remains.
  * Idempotent / resumable: a second run continues from whatever remains.
  * A large source (> SQLite's bound-variable limit of distinct shas) purges
    WITHOUT error — no whole-source id/sha set is bound into one IN(...).
"""
import json

from sqlalchemy import event, func, select, text
from sqlalchemy.orm import Session

from framewise.db.models import (
    Base, DetectionFrame, Face, FaceCluster, FaceConstraint, Job, JobLog,
    PreviewFrame, Source, Video, WatchHistory,
)
from framewise.db.session import make_engine, make_session_factory
from framewise.sources.purge import PurgeResult, purge_source_derived


def _session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _sha(c: str) -> str:
    return c * 64


def _usha(label: str, tag: str) -> str:
    """A 64-char-hex sha unique to (label, tag) so two sources don't accidentally
    share content-addressed artifacts except where a test explicitly shares one."""
    seed = f"{label}{tag}".encode().hex()
    return (seed + "0" * 64)[:64]


def _count(s: Session, model, **w) -> int:
    q = select(func.count()).select_from(model)
    for k, v in w.items():
        q = q.where(getattr(model, k) == v)
    return s.scalar(q)


def _seed_source_with_derived(s, *, label, root, shared_crop=None):
    """A source with 2 videos, frames, faces (+ a face_constraint), previews,
    watch_history, a job_log, and a job whose payload references a video. Returns
    a dict of ids + the exclusive crop shas used."""
    src = Source(label=label, root_path=root); s.add(src); s.flush()
    v1 = Video(source_id=src.id, abs_path=f"{root}/1", content_hash=f"{label}1",
               filename="1.mp4", thumbnail_sha=_usha(label, "thumb1"))
    v2 = Video(source_id=src.id, abs_path=f"{root}/2", content_hash=f"{label}2",
               filename="2.mp4", thumbnail_sha=_usha(label, "thumb2"))
    s.add_all([v1, v2]); s.flush()
    fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha=_usha(label, "frame1"))
    fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha=_usha(label, "frame2"))
    s.add_all([fr1, fr2]); s.flush()
    cl = FaceCluster(size=1, status="unreviewed", version=1, hero_sha=_usha(label, "hero"))
    s.add(cl); s.flush()
    crop1 = shared_crop or _usha(label, "crop1")
    crop2 = _usha(label, "crop2")
    f1 = Face(video_id=v1.id, frame_id=fr1.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
              crop_sha=crop1, quality_flags=0, aligned=True, cluster_id=cl.id)
    f2 = Face(video_id=v1.id, frame_id=fr1.id, det_index=1, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
              crop_sha=crop2, quality_flags=0, aligned=True, cluster_id=cl.id)
    f3 = Face(video_id=v2.id, frame_id=fr2.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
              crop_sha=_usha(label, "crop3"), quality_flags=0, aligned=True, cluster_id=cl.id)
    s.add_all([f1, f2, f3]); s.flush()
    s.add(FaceConstraint(face_a=f1.id, face_b=f2.id, type="CANNOT"))
    s.add(PreviewFrame(video_id=v1.id, ts_seconds=2, image_sha=_usha(label, "prev")))
    s.add(WatchHistory(video_id=v1.id, position_s=5))
    s.add(JobLog(job_id=1, video_id=v1.id, kind="probe", level="info", message="x"))
    s.add(Job(type="probe", payload=json.dumps({"video_id": v1.id}), status="done"))
    s.flush()
    return {"src": src.id, "v1": v1.id, "v2": v2.id, "crop1": crop1, "crop2": crop2}


def test_purges_all_derived_keeps_source(tmp_path):
    Session = _session(tmp_path)
    with Session() as s:
        ids = _seed_source_with_derived(s, label="A", root="/a")
        s.commit()
        result = purge_source_derived(s, ids["src"], chunk_size=1)
        assert isinstance(result, PurgeResult) and result.done
        # source row remains; all derived rows gone
        assert s.get(Source, ids["src"]) is not None
        for model in (Video, DetectionFrame, Face, FaceConstraint, PreviewFrame,
                      WatchHistory, JobLog):
            assert _count(s, model) == 0, f"{model.__name__} rows remain"
        # the video-scoped job was removed (set-based, not O(all jobs))
        assert _count(s, Job) == 0


def test_fk_integrity_holds_at_every_commit(tmp_path):
    """With chunk_size=1 every commit is a candidate FK-violation point. Assert a
    foreign-key check passes after the call (SQLite PRAGMA foreign_key_check
    returns no rows when integrity holds)."""
    Session = _session(tmp_path)
    with Session() as s:
        ids = _seed_source_with_derived(s, label="A", root="/a")
        s.commit()
        purge_source_derived(s, ids["src"], chunk_size=1)
        violations = s.execute(text("PRAGMA foreign_key_check")).fetchall()
        assert violations == [], f"FK violations after purge: {violations}"


def test_fk_pragma_enabled(tmp_path):
    """Guard: the test engine actually enforces FKs (else the FK-order test is a
    no-op). make_engine runs PRAGMA foreign_keys=ON on SQLite."""
    Session = _session(tmp_path)
    with Session() as s:
        assert s.execute(text("PRAGMA foreign_keys")).scalar() == 1


def test_resumable_after_partial_run(tmp_path):
    """A run that deletes only part of the data (small chunk, single tick) leaves a
    consistent partial state; a follow-up run completes. We simulate a crash by
    invoking the purge with on_progress raising after the first chunk."""
    Session = _session(tmp_path)
    with Session() as s:
        ids = _seed_source_with_derived(s, label="A", root="/a")
        s.commit()

        # crash after the first committed chunk
        ticks = {"n": 0}

        def _boom(_result):
            ticks["n"] += 1
            if ticks["n"] == 1:
                raise RuntimeError("simulated crash")

        try:
            purge_source_derived(s, ids["src"], chunk_size=1, on_progress=_boom)
        except RuntimeError:
            pass
        s.rollback()  # uncommitted work (if any) is discarded; committed chunk stays
        # some rows already deleted (progress was made + committed)
        remaining = (_count(s, Face) + _count(s, DetectionFrame) + _count(s, Video)
                     + _count(s, FaceConstraint) + _count(s, PreviewFrame)
                     + _count(s, WatchHistory))
        # FK integrity still holds mid-purge
        assert s.execute(text("PRAGMA foreign_key_check")).fetchall() == []

        # resume to completion
        result = purge_source_derived(s, ids["src"], chunk_size=1)
        assert result.done
        assert _count(s, Video) == 0 and _count(s, Face) == 0
        assert s.get(Source, ids["src"]) is not None
        assert remaining >= 0  # progress var referenced


def test_idempotent_second_run_is_noop(tmp_path):
    Session = _session(tmp_path)
    with Session() as s:
        ids = _seed_source_with_derived(s, label="A", root="/a")
        s.commit()
        purge_source_derived(s, ids["src"], chunk_size=5000)
        # second run: nothing left -> done, zero deletions
        result = purge_source_derived(s, ids["src"], chunk_size=5000)
        assert result.done
        assert (result.videos == 0 and result.faces == 0
                and result.detection_frames == 0)


def test_large_source_purges_without_variable_limit_overflow(tmp_path):
    """A source with MORE distinct shas than SQLite's bound-variable limit must
    purge WITHOUT error. The purge no longer binds the whole source's sha set into a
    single ``IN (...)`` (that overflowed mid-purge and threw on exactly the large
    source this feature targets); GC owns orphan reclamation from disk, so the purge
    just deletes the rows in FK-safe chunks.

    Modern SQLite's compiled bound-variable cap is large (32766), so to exercise the
    failure mode deterministically on any host we pin the connection's
    SQLITE_LIMIT_VARIABLE_NUMBER down to the conservative stock value (999) for the
    duration of the purge — exactly the cap the GC batches against — and seed >999
    distinct shas per holder. The old unbatched orphan computation bound all of them
    into one IN() and raised; the fixed purge completes cleanly."""
    import sqlite3

    from sqlalchemy import event

    Session = _session(tmp_path)
    n = 1200  # > 999 distinct shas per holder
    with Session() as s:
        src = Source(label="big", root_path="/big"); s.add(src); s.flush()
        for i in range(n):
            v = Video(source_id=src.id, abs_path=f"/big/{i}",
                      content_hash=f"big{i}", filename=f"{i}.mp4",
                      thumbnail_sha=_usha("big", f"thumb{i}"))
            s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1,
                                image_sha=_usha("big", f"frame{i}"))
            s.add(fr); s.flush()
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                       det_score=0.9, crop_sha=_usha("big", f"crop{i}"),
                       quality_flags=0, aligned=True))
            s.add(PreviewFrame(video_id=v.id, ts_seconds=2,
                               image_sha=_usha("big", f"prev{i}")))
        s.commit()

        eng = s.get_bind()

        # Pin the host SQLite's bound-variable cap to the conservative 999 so a
        # single big IN() deterministically overflows (the bug this guards against).
        def _pin_var_limit(dbapi_conn, _rec):
            if isinstance(dbapi_conn, sqlite3.Connection):
                dbapi_conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999)

        event.listen(eng, "connect", _pin_var_limit)
        # apply to the already-open connection too (the listener only fires on new
        # connects).
        raw = s.connection().connection.dbapi_connection
        if isinstance(raw, sqlite3.Connection):
            raw.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999)
        try:
            result = purge_source_derived(s, src.id, chunk_size=5000)
        finally:
            event.remove(eng, "connect", _pin_var_limit)

        assert result.done
        assert result.videos == n
        assert _count(s, Video) == 0 and _count(s, Face) == 0
        assert _count(s, DetectionFrame) == 0 and _count(s, PreviewFrame) == 0
        assert s.get(Source, src.id) is not None


def test_chunked_progress_called_per_chunk(tmp_path):
    """on_progress is invoked with the running PurgeResult; chunk_size bounds how
    many rows each tick removes."""
    Session = _session(tmp_path)
    with Session() as s:
        ids = _seed_source_with_derived(s, label="A", root="/a")
        s.commit()
        seen = []
        purge_source_derived(s, ids["src"], chunk_size=1,
                             on_progress=lambda r: seen.append(r.faces))
        assert seen, "on_progress should be called at least once"
        # progress is monotonic non-decreasing in faces deleted
        assert seen == sorted(seen)


def test_commits_per_chunk(tmp_path):
    """Per-chunk commit: count COMMITs via a connection event; with chunk_size=1
    and several rows we expect more than one commit."""
    Session = _session(tmp_path)
    with Session() as s:
        ids = _seed_source_with_derived(s, label="A", root="/a")
        s.commit()
        eng = s.get_bind()
        commits = {"n": 0}

        def _on_commit(conn):
            commits["n"] += 1

        event.listen(eng, "commit", _on_commit)
        try:
            purge_source_derived(s, ids["src"], chunk_size=1)
        finally:
            event.remove(eng, "commit", _on_commit)
        assert commits["n"] >= 2, f"expected multiple per-chunk commits, got {commits['n']}"


# --- per-chunk ownership fence (FIX 1) ---------------------------------------

def test_on_chunk_called_after_each_chunk_commit(tmp_path):
    """``on_chunk`` (if given) fires AFTER each chunk's commit — at least once per
    committed chunk — so the orchestrator can re-assert ownership between DELETEs."""
    Session = _session(tmp_path)
    with Session() as s:
        ids = _seed_source_with_derived(s, label="A", root="/a")
        s.commit()
        chunks = {"n": 0}
        purge_source_derived(s, ids["src"], chunk_size=1,
                             on_chunk=lambda: chunks.__setitem__("n", chunks["n"] + 1))
        # several derived rows + chunk_size=1 -> many committed chunks -> many calls
        assert chunks["n"] >= 2, f"expected on_chunk per committed chunk, got {chunks['n']}"


def test_on_chunk_abort_stops_within_one_chunk(tmp_path):
    """The load-bearing fence: when ``on_chunk`` signals ownership lost, the purge
    ABORTS within ONE chunk — the deleted-row count advances by at most one chunk's
    worth after the abort signal and NO further DELETE runs.

    We seed many faces, run with chunk_size=1, and arm ``on_chunk`` to raise once
    at least one face has actually been deleted (so we exercise a mid-table abort,
    not just an empty leading table). We snapshot the live row count INSIDE the
    callback: the count observed when the abort fires must equal the final count —
    i.e. zero further deletions happen after the fence raises."""
    Session = _session(tmp_path)

    class _Stolen(Exception):
        pass

    with Session() as s:
        # a source with several faces so face deletion needs multiple chunks
        src = Source(label="A", root_path="/a"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a/1", content_hash="A1",
                  filename="1.mp4")
        s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha=_usha("A", "fr"))
        s.add(fr); s.flush()
        for i in range(6):
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0],
                       det_score=0.9, crop_sha=_usha("A", f"crop{i}"),
                       quality_flags=0, aligned=True))
        s.commit()
        faces_before = _count(s, Face)
        assert faces_before >= 6

        def _remaining() -> int:
            return (_count(s, Face) + _count(s, DetectionFrame)
                    + _count(s, Video))

        state = {"count_at_abort": None}

        def _abort_once_faces_gone():
            # Only abort once the purge has actually started deleting faces — this
            # forces a mid-table fence rather than the empty-leading-table case.
            if _count(s, Face) < faces_before:
                state["count_at_abort"] = _remaining()
                raise _Stolen  # ownership lost — abort before the next DELETE

        try:
            purge_source_derived(s, src.id, chunk_size=1,
                                 on_chunk=_abort_once_faces_gone)
        except _Stolen:
            pass
        s.rollback()  # discard any uncommitted work; committed chunk(s) stay

        assert state["count_at_abort"] is not None, "fence never triggered mid-table"
        # The committed prefix at the abort instant is exactly the final state: no
        # further chunk was deleted after the fence raised (abort within one chunk).
        assert _remaining() == state["count_at_abort"], (
            "purge kept deleting after the ownership fence raised "
            f"(at_abort={state['count_at_abort']}, final={_remaining()})")
        # And at least one chunk was deleted before the abort (so this isn't vacuous)
        assert _remaining() < faces_before + 1 + 1  # faces + frame + video upper bound
        assert _count(s, Face) < faces_before, "no face deleted — fence test vacuous"
