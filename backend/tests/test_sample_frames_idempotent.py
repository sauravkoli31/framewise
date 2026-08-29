import os
"""SAMPLE_FRAMES must be idempotent: a re-run for the same video (mtime rescan
resets it to PENDING; a crash between the handler commit and q.complete replays
the job on reclaim) must not accumulate duplicate PreviewFrame/DetectionFrame
rows — there is no unique constraint on (video_id, ts_seconds) to catch it."""
from sqlalchemy import func, select

from framewise.contracts.enums import VideoStatus
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import (
    Base, DetectionFrame, Face, FaceCluster, FaceConstraint, Person,
    PreviewFrame, Source, Video,
)

import framewise.media.handlers as H


def _setup(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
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


def test_rerun_clears_prior_faces_before_frames(tmp_path, monkeypatch):
    """Issue #6 regression: an mtime rescan of an ALREADY-processed video re-runs
    SAMPLE_FRAMES (which resets the video to PENDING). SAMPLE_FRAMES runs BEFORE
    DETECT_FACES, so the video still carries the prior run's Face rows, and each
    Face.frame_id references a DetectionFrame row. Deleting DetectionFrame while
    those faces still point at it violates the faces.frame_id FK (enforced by
    PostgreSQL foreign-key enforcement), the txn rolls back, and the video is left FAILED.
    sample_frames_video must clear the video's Face rows first (as detect_faces
    does) so re-sampling succeeds and hands off to detection cleanly."""
    eng, Session = _setup(tmp_path)
    _fake_frames(monkeypatch)

    with Session() as s:
        src = Source(label="m", root_path=str(tmp_path))
        s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path=str(tmp_path / "a.mp4"),
                  content_hash="cafe", filename="a.mp4",
                  status=VideoStatus.SAMPLING.value, duration=2.0)
        s.add(v); s.flush()
        vid = v.id
        # State a completed DETECT_FACES would have left: detection frames plus
        # Face rows referencing them via faces.frame_id.
        fr = DetectionFrame(video_id=vid, ts_seconds=9.5, image_sha="ee" * 32)
        s.add(fr); s.flush()
        s.add(Face(video_id=vid, frame_id=fr.id, det_index=0,
                   bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9, crop_sha="ff" * 32,
                   quality_flags=0, aligned=True))
        s.commit()

    # Re-sample (the rescan replay). Must NOT raise an FK IntegrityError.
    with eng.connect() as conn:
        H.sample_frames_video({"video_id": vid}, {"conn": conn})

    with Session() as s:
        v = s.get(Video, vid)
        assert v.status == VideoStatus.DETECTING.value, \
            f"expected re-sample to hand off to detection, got {v.status!r} " \
            f"(error={v.error!r})"
        # Prior faces were cleared; detection re-runs to regenerate them.
        assert s.scalar(select(func.count(Face.id))
                        .where(Face.video_id == vid)) == 0
        detection_ts = sorted(s.scalars(select(DetectionFrame.ts_seconds)
                                        .where(DetectionFrame.video_id == vid)))
        assert detection_ts == [0.5], f"stale detection rows survived: {detection_ts}"


def test_rerun_clears_faces_with_constraints(tmp_path, monkeypatch):
    """Issue #6 edge: a rescanned video may carry manual CANNOT face_constraints
    referencing its faces (face_constraints.face_a/face_b -> faces.id, no ondelete,
    RESTRICT). Clearing the faces while those constraints still reference them
    violates that FK too, so the re-sample must clear the video's constraints
    BEFORE its faces (FK-safe order, mirroring sources/purge: constraints -> faces
    -> frames). The stale constraints reference face ids that no longer exist after
    re-detection, so dropping them is correct."""
    eng, Session = _setup(tmp_path)
    _fake_frames(monkeypatch)

    with Session() as s:
        src = Source(label="m", root_path=str(tmp_path))
        s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path=str(tmp_path / "a.mp4"),
                  content_hash="cafe", filename="a.mp4",
                  status=VideoStatus.SAMPLING.value, duration=2.0)
        s.add(v); s.flush()
        vid = v.id
        fr = DetectionFrame(video_id=vid, ts_seconds=9.5, image_sha="ee" * 32)
        s.add(fr); s.flush()
        f1 = Face(video_id=vid, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                  det_score=0.9, crop_sha="f1" * 32, quality_flags=0, aligned=True)
        f2 = Face(video_id=vid, frame_id=fr.id, det_index=1, bbox=[0.0, 0.0, 1.0, 1.0],
                  det_score=0.9, crop_sha="f2" * 32, quality_flags=0, aligned=True)
        s.add_all([f1, f2]); s.flush()
        s.add(FaceConstraint(face_a=f1.id, face_b=f2.id, type="CANNOT"))
        s.commit()

    with eng.connect() as conn:
        H.sample_frames_video({"video_id": vid}, {"conn": conn})

    with Session() as s:
        v = s.get(Video, vid)
        assert v.status == VideoStatus.DETECTING.value, \
            f"expected re-sample to hand off to detection, got {v.status!r} " \
            f"(error={v.error!r})"
        assert s.scalar(select(func.count(Face.id))
                        .where(Face.video_id == vid)) == 0
        assert s.scalar(select(func.count(FaceConstraint.id))) == 0, \
            "stale face_constraints survived re-sample"


def test_rerun_only_affects_target_video(tmp_path, monkeypatch):
    """Issue #6 edge: re-sampling one video must delete only its own faces/frames —
    another video's faces, frames and status are untouched (deletes are scoped by
    video_id, not global)."""
    eng, Session = _setup(tmp_path)
    _fake_frames(monkeypatch)

    with Session() as s:
        src = Source(label="m", root_path=str(tmp_path))
        s.add(src); s.flush()
        va = Video(source_id=src.id, abs_path=str(tmp_path / "a.mp4"), content_hash="a",
                   filename="a.mp4", status=VideoStatus.SAMPLING.value, duration=2.0)
        vb = Video(source_id=src.id, abs_path=str(tmp_path / "b.mp4"), content_hash="b",
                   filename="b.mp4", status=VideoStatus.READY.value, duration=2.0)
        s.add_all([va, vb]); s.flush()
        vaid, vbid = va.id, vb.id
        fra = DetectionFrame(video_id=vaid, ts_seconds=9.5, image_sha="fra")
        frb = DetectionFrame(video_id=vbid, ts_seconds=9.5, image_sha="frb")
        s.add_all([fra, frb]); s.flush()
        s.add(Face(video_id=vaid, frame_id=fra.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                   det_score=0.9, crop_sha="ca", quality_flags=0, aligned=True))
        s.add(Face(video_id=vbid, frame_id=frb.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                   det_score=0.9, crop_sha="cb", quality_flags=0, aligned=True))
        s.commit()

    with eng.connect() as conn:
        H.sample_frames_video({"video_id": vaid}, {"conn": conn})

    with Session() as s:
        # untouched video keeps its face, frame and status
        assert s.scalar(select(func.count(Face.id)).where(Face.video_id == vbid)) == 1
        assert s.scalar(select(func.count(DetectionFrame.id))
                        .where(DetectionFrame.video_id == vbid)) == 1
        assert s.get(Video, vbid).status == VideoStatus.READY.value
        # re-sampled video: prior face cleared, re-detection pending
        assert s.scalar(select(func.count(Face.id)).where(Face.video_id == vaid)) == 0


def test_rerun_clears_cluster_and_person_assigned_faces(tmp_path, monkeypatch):
    """Issue #6 edge: faces already assigned to a cluster/person (cluster_id and
    person_id set) are still cleared cleanly on re-sample — those FKs live on the
    Face row being deleted, so removing the child is always allowed and the
    cluster/person rows themselves survive."""
    eng, Session = _setup(tmp_path)
    _fake_frames(monkeypatch)

    with Session() as s:
        src = Source(label="m", root_path=str(tmp_path))
        s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path=str(tmp_path / "a.mp4"), content_hash="cafe",
                  filename="a.mp4", status=VideoStatus.SAMPLING.value, duration=2.0)
        s.add(v); s.flush()
        vid = v.id
        fr = DetectionFrame(video_id=vid, ts_seconds=9.5, image_sha="fr")
        s.add(fr); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        c = FaceCluster(person_id=p.id, size=1, status="named", version=1)
        s.add(c); s.flush()
        pid, cid = p.id, c.id
        s.add(Face(video_id=vid, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha="c", quality_flags=0, aligned=True, cluster_id=cid, person_id=pid))
        s.commit()

    with eng.connect() as conn:
        H.sample_frames_video({"video_id": vid}, {"conn": conn})

    with Session() as s:
        assert s.get(Video, vid).status == VideoStatus.DETECTING.value
        assert s.scalar(select(func.count(Face.id)).where(Face.video_id == vid)) == 0
        # only the face link was removed; the cluster and person rows survive
        assert s.get(Person, pid) is not None
        assert s.get(FaceCluster, cid) is not None
