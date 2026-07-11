"""SAMPLE_FRAMES must be idempotent: a re-run for the same video (mtime rescan
resets it to PENDING; a crash between the handler commit and q.complete replays
the job on reclaim) must not accumulate duplicate PreviewFrame/DetectionFrame
rows — there is no unique constraint on (video_id, ts_seconds) to catch it."""
from sqlalchemy import func, select

from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, DetectionFrame, PreviewFrame, Source, Video

import framewise.media.handlers as H


def _setup(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def _fake_frames(monkeypatch):
    """Replace the ffmpeg-backed samplers with deterministic fixed outputs."""
    monkeypatch.setattr(
        H.frames_mod, "sample_preview_frames",
        lambda path, dur, count, data_dir: [(0.0, "aa" * 32), (1.0, "bb" * 32)])
    monkeypatch.setattr(
        H.frames_mod, "sample_detection_frames",
        lambda path, dur, data_dir: [(0.5, "cc" * 32)])


def test_rerun_does_not_duplicate_frame_rows(tmp_path, monkeypatch):
    eng, Session = _setup(tmp_path)
    _fake_frames(monkeypatch)

    with Session() as s:
        src = Source(label="m", root_path=str(tmp_path))
        s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path=str(tmp_path / "a.mp4"),
                  content_hash="cafe", filename="a.mp4", status="sampling",
                  duration=2.0)
        s.add(v); s.flush()
        vid = v.id
        s.commit()

    # Run the handler twice — the replay a reclaimed job or a PENDING-reset
    # rescan produces. Row counts must match ONE run's output, not two.
    with eng.connect() as conn:
        H.sample_frames_video({"video_id": vid}, {"conn": conn})
        H.sample_frames_video({"video_id": vid}, {"conn": conn})

    with Session() as s:
        previews = s.scalar(select(func.count(PreviewFrame.id))
                            .where(PreviewFrame.video_id == vid))
        detections = s.scalar(select(func.count(DetectionFrame.id))
                              .where(DetectionFrame.video_id == vid))
        assert previews == 2, f"expected 2 preview frames after re-run, got {previews}"
        assert detections == 1, f"expected 1 detection frame after re-run, got {detections}"


def test_rerun_replaces_stale_frames(tmp_path, monkeypatch):
    """A re-run after the sampler output changed (e.g. the file was replaced and
    re-probed) must leave ONLY the fresh rows, not a mix of old + new."""
    eng, Session = _setup(tmp_path)
    _fake_frames(monkeypatch)

    with Session() as s:
        src = Source(label="m", root_path=str(tmp_path))
        s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path=str(tmp_path / "a.mp4"),
                  content_hash="cafe", filename="a.mp4", status="sampling",
                  duration=2.0)
        s.add(v); s.flush()
        vid = v.id
        # Stale rows from a prior run of a different version of the file.
        s.add(PreviewFrame(video_id=vid, ts_seconds=9.0, image_sha="dd" * 32))
        s.add(DetectionFrame(video_id=vid, ts_seconds=9.5, image_sha="ee" * 32))
        s.commit()

    with eng.connect() as conn:
        H.sample_frames_video({"video_id": vid}, {"conn": conn})

    with Session() as s:
        preview_ts = sorted(s.scalars(select(PreviewFrame.ts_seconds)
                                      .where(PreviewFrame.video_id == vid)))
        detection_ts = sorted(s.scalars(select(DetectionFrame.ts_seconds)
                                        .where(DetectionFrame.video_id == vid)))
        assert preview_ts == [0.0, 1.0], f"stale preview rows survived: {preview_ts}"
        assert detection_ts == [0.5], f"stale detection rows survived: {detection_ts}"
