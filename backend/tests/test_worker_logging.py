import os
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, JobLog
from framewise.contracts.enums import JobType, VideoStatus
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
import framewise.media.handlers as H
import framewise.faces.handlers  # noqa: F401


def test_pipeline_writes_lifecycle_logs(tmp_path, video_clip, monkeypatch):
    data = tmp_path / "data"; monkeypatch.setattr(H, "DATA_DIR", data)
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    srcdir = tmp_path / "lib"; srcdir.mkdir()
    (video_clip("one.mp4", seconds=1)).rename(srcdir / "one.mp4")
    with Session() as s:
        src = Source(label="lib", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()
    with eng.connect() as conn:
        for _ in range(500):
            if not run_once(conn, "w1"):
                break
    with Session() as s:
        logs = list(s.scalars(select(JobLog).order_by(JobLog.id)))
        kinds = {g.kind for g in logs}
        # every step logged a 'started' and a 'done' lifecycle line
        assert "probe" in kinds and "scan_source" in kinds
        started = [g for g in logs if g.message == "started"]
        done = [g for g in logs if g.message.startswith("done in")]
        assert len(started) >= 3 and len(done) >= 3
        # a video_id is attached to per-video steps
        assert any(g.video_id is not None for g in logs)
