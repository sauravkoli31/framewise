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


def test_detect_claims_before_remaining_sample_frames(tmp_path, video_clip, monkeypatch):
    """Depth-first pipelining: once a video's frames are sampled, its
    DETECT_FACES job outranks the other videos' still-queued SAMPLE_FRAMES,
    so detection overlaps sampling instead of running as a final stage wave."""
    from framewise.db.models import Job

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

    def count(s, job_type, status):
        return s.scalar(select(func.count()).select_from(Job).where(
            Job.type == job_type.value, Job.status == status))

    with eng.connect() as conn:
        # Drive the pipeline until exactly one SAMPLE_FRAMES has completed.
        for _ in range(50):
            assert run_once(conn, "w1"), "queue drained before first sample completed"
            with Session() as s:
                if count(s, JobType.SAMPLE_FRAMES, "done") == 1:
                    break
        else:
            raise AssertionError("first SAMPLE_FRAMES never completed")

        # The decisive claim: the sampled video's DETECT_FACES must win over
        # the other video's still-queued SAMPLE_FRAMES.
        assert run_once(conn, "w1")

    with Session() as s:
        assert count(s, JobType.DETECT_FACES, "done") == 1, (
            "next claim after a sample completes should be that video's DETECT_FACES")
        assert count(s, JobType.SAMPLE_FRAMES, "queued") == 1, (
            "the second video's SAMPLE_FRAMES should still be queued")
