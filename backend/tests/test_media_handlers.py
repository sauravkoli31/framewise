import json
from sqlalchemy import select, text
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, PreviewFrame, DetectionFrame
from framewise.contracts.enums import JobType, VideoStatus
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
import framewise.media.handlers  # noqa: F401  (registers handlers)


def _drain(engine, worker_id="w1", limit=200):
    with engine.connect() as conn:
        for _ in range(limit):
            if not run_once(conn, worker_id):
                break


def test_full_pipeline_makes_a_video_ready(tmp_path, video_clip, monkeypatch):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}")
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)

    # one real clip in a source dir
    srcdir = tmp_path / "media"; srcdir.mkdir()
    clip = video_clip("a.mp4", seconds=3)
    clip.rename(srcdir / "a.mp4")

    with Session() as s:
        src = Source(label="m", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()

    # run the worker until idle (SCAN -> PROBE -> THUMBNAIL -> SAMPLE_FRAMES)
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
