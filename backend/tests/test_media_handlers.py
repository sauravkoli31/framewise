import os
from sqlalchemy import func, select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, PreviewFrame, DetectionFrame, Job
from framewise.contracts.enums import JobType, VideoStatus
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
import framewise.media.handlers  # noqa: F401  (registers media pipeline)
import framewise.faces.handlers  # noqa: F401  (registers DETECT_FACES, required after Plan 2a)


def _drain(engine, worker_id="w1", limit=200):
    with engine.connect() as conn:
        for _ in range(limit):
            if not run_once(conn, worker_id):
                break


def test_full_pipeline_makes_a_video_ready(tmp_path, video_clip, monkeypatch):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)

    # one real clip in a source dir
    srcdir = tmp_path / "media"; srcdir.mkdir()
    clip = video_clip("a.mp4", seconds=3)
    clip.rename(srcdir / "a.mp4")

    with Session() as s:
        src = Source(label="m", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()

    # run the worker until idle (SCAN -> PROBE -> THUMBNAIL -> SAMPLE_FRAMES).
    # DATA_DIR is read from settings at import time, so an env var set here would
    # be too late; patch the module global directly (the handlers read it at call
    # time). This is the correct mechanism — do not replace with setenv.
    import framewise.media.handlers as H
    monkeypatch.setattr(H, "DATA_DIR", tmp_path / "data")
    _drain(eng)

    with Session() as s:
        v = s.scalar(select(Video))
        assert v is not None
        assert v.status == VideoStatus.READY.value
        assert v.video_codec == "h264" and v.playable is True
        assert v.thumbnail_sha is not None
        assert s.scalar(select(PreviewFrame)) is not None
        assert s.scalar(select(DetectionFrame)) is not None
        # the pipeline must complete with NO failed jobs (a retry could otherwise
        # mask a real failure behind an eventually-READY video)
        assert s.scalar(select(func.count()).select_from(Job).where(Job.status == "failed")) == 0


def test_rescan_does_not_reprocess_ready_videos(tmp_path, video_clip, monkeypatch):
    import framewise.media.handlers as H
    monkeypatch.setattr(H, "DATA_DIR", tmp_path / "data")
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    srcdir = tmp_path / "media"; srcdir.mkdir()
    video_clip("a.mp4", seconds=3).rename(srcdir / "a.mp4")
    with Session() as s:
        src = Source(label="m", root_path=str(srcdir)); s.add(src); s.flush()
        src_id = src.id
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src_id}); s.commit()
    _drain(eng)
    with Session() as s:
        assert s.scalar(select(Video)).status == VideoStatus.READY.value  # first pass done
    # rescan the same (now READY) video: the created-guard must skip reprocessing
    with Session() as s:
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src_id}); s.commit()
    _drain(eng)
    with Session() as s:
        assert s.scalar(select(Video)).status == VideoStatus.READY.value
        # only the FIRST scan probed the video; the rescan enqueued no new PROBE
        assert s.scalar(select(func.count()).select_from(Job).where(Job.type == "probe")) == 1
        assert s.scalar(select(func.count()).select_from(Job).where(Job.status == "failed")) == 0


def test_handler_failure_marks_video_failed(tmp_path, monkeypatch):
    # a handler that raises (here: PROBE on a missing file) must leave the video
    # in FAILED status with an error recorded — the UI and Plan 2 rely on it.
    import framewise.media.handlers as H
    monkeypatch.setattr(H, "DATA_DIR", tmp_path / "data")
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="m", root_path=str(tmp_path)); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path=str(tmp_path / "ghost.mp4"),
                  content_hash="deadbeef", filename="ghost.mp4", status="pending")
        s.add(v); s.flush()
        vid = v.id
        q.enqueue(s, JobType.PROBE, {"video_id": vid}); s.commit()
    _drain(eng)
    with Session() as s:
        v = s.get(Video, vid)
        assert v.status == VideoStatus.FAILED.value
        assert v.error  # an error message was recorded
        assert s.scalar(select(func.count()).select_from(Job).where(Job.status == "failed")) == 1
