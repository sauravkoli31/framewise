import os
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, PreviewFrame, DetectionFrame
from framewise.contracts.enums import JobType, VideoStatus
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
import framewise.media.handlers as H
import framewise.faces.handlers  # noqa: F401  (registers DETECT_FACES, required after Plan 2a)


def test_two_clip_folder_indexes_to_ready(tmp_path, video_clip, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setattr(H, "DATA_DIR", data)
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)

    srcdir = tmp_path / "lib"; srcdir.mkdir()
    for name in ("one.mp4", "two.mp4"):
        clip = video_clip(name, seconds=2)
        clip.rename(srcdir / name)

    with Session() as s:
        src = Source(label="lib", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()

    with eng.connect() as conn:
        for _ in range(500):
            if not run_once(conn, "w1"):
                break

    with Session() as s:
        vids = list(s.scalars(select(Video)))
        assert len(vids) == 2
        assert all(v.status == VideoStatus.READY.value for v in vids)
        assert all(v.thumbnail_sha and v.duration and v.video_codec == "h264" for v in vids)
        assert s.scalar(select(func.count()).select_from(PreviewFrame)) >= 2
        assert s.scalar(select(func.count()).select_from(DetectionFrame)) >= 2
        # no failed jobs
        from framewise.db.models import Job
        failed = s.scalar(select(func.count()).select_from(Job).where(Job.status == "failed"))
        assert failed == 0
