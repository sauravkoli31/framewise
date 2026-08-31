import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import func, select

from framewise.contracts.enums import ClusterStatus, JobType, VideoStatus
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import Base, Face, FaceCluster, Job, Person, Source, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
import framewise.media.handlers  # noqa: F401
import framewise.faces.handlers as FH  # noqa: F401 (registers DETECT_FACES)

FACES = Path(__file__).resolve().parents[2] / "fixtures" / "faces"


def _face_clip(dst: Path):
    """Build a 2s clip from a still face image so detection frames contain a face."""
    img = FACES / "personA_1.jpg"
    if not img.exists():
        import pytest
        pytest.skip("face fixture missing")
    ff = shutil.which("ffmpeg")
    subprocess.run(
        [ff, "-y", "-loop", "1", "-i", str(img), "-t", "2",
         "-r", "10", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-vf", "scale=640:640", str(dst)],
        check=True, capture_output=True,
    )


def _drain(eng):
    with eng.connect() as conn:
        for _ in range(500):
            if not run_once(conn, "w1"):
                break


def test_detect_faces_stores_faces_with_embeddings(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setattr("framewise.media.handlers.DATA_DIR", data)
    monkeypatch.setattr(FH, "DATA_DIR", data)
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    srcdir = tmp_path / "media"
    srcdir.mkdir()
    _face_clip(srcdir / "face.mp4")
    with Session() as s:
        src = Source(label="m", root_path=str(srcdir))
        s.add(src)
        s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id})
        s.commit()
    _drain(eng)
    with Session() as s:
        v = s.scalar(select(Video))
        assert v.status == VideoStatus.READY.value
        faces = list(s.scalars(select(Face)))
        assert len(faces) >= 1
        f = faces[0]
        assert f.embedding is not None and len(f.embedding) == 512
        assert np.linalg.norm(np.asarray(f.embedding, np.float32)) == pytest.approx(1.0)
        assert f.crop_sha and artifact_path(data, ArtifactKind.CROP, f.crop_sha).exists()
        assert f.cluster_id is None and f.person_id is None  # clustering is Plan 2b
        assert s.scalar(select(func.count()).select_from(Face)) == len(faces)


def _face_clip_long(dst: Path, duration: int = 10):
    """Build a longer clip (default 10s) from a still face image so that the
    detection-frame sampler extracts multiple frames (floor >= 2 at 10s)."""
    img = FACES / "personA_1.jpg"
    if not img.exists():
        import pytest
        pytest.skip("face fixture missing")
    ff = shutil.which("ffmpeg")
    subprocess.run(
        [ff, "-y", "-loop", "1", "-i", str(img), "-t", str(duration),
         "-r", "5", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-vf", "scale=640:640", str(dst)],
        check=True, capture_output=True,
    )


def test_detect_faces_deduplicates_crops_within_video(tmp_path, monkeypatch):
    # face_clip_long loops ONE face image for 10s so the detection-frame
    # sampler extracts multiple frames → multiple Face rows from the same identity.
    # Within-video group count == 1 → all rows share exactly ONE crop_sha.
    data = tmp_path / "data"
    monkeypatch.setattr("framewise.media.handlers.DATA_DIR", data)
    monkeypatch.setattr(FH, "DATA_DIR", data)
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    srcdir = tmp_path / "media"
    srcdir.mkdir()
    _face_clip_long(srcdir / "face.mp4")
    with Session() as s:
        src = Source(label="m", root_path=str(srcdir))
        s.add(src)
        s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id})
        s.commit()
    _drain(eng)
    with Session() as s:
        v = s.scalar(select(Video))
        rows = list(s.scalars(select(Face).where(Face.video_id == v.id)))
        assert len(rows) >= 2                                    # multiple detections stored
        crop_shas = {f.crop_sha for f in rows}
        assert len(crop_shas) == 1                               # single looped face → one crop
        assert len(crop_shas) < len(rows)                        # crops deduped to distinct faces
        assert all(f.crop_sha is not None for f in rows)         # every face points at a rep crop
        assert all(f.embedding is not None for f in rows)        # all embeddings preserved


def test_video_ready_after_detect_without_recluster(tmp_path, monkeypatch):
    """F17: a video flips to READY in the DETECT_FACES transaction itself —
    readiness is per-video and never waits on the global coalesced RECLUSTER,
    which remains enqueued as a consolidation/maintenance pass."""
    from framewise.db.models import Job
    data = tmp_path / "data"
    monkeypatch.setattr("framewise.media.handlers.DATA_DIR", data)
    monkeypatch.setattr(FH, "DATA_DIR", data)
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    srcdir = tmp_path / "media"; srcdir.mkdir()
    _face_clip_long(srcdir / "face.mp4")
    with Session() as s:
        src = Source(label="m", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()

    # Drive the pipeline ONLY until DETECT_FACES completes; do not let the
    # queued RECLUSTER run.
    with eng.connect() as conn:
        for _ in range(50):
            assert run_once(conn, "w1"), "queue drained before detect completed"
            with Session() as s:
                if s.scalar(select(func.count()).select_from(Job).where(
                        Job.type == JobType.DETECT_FACES.value,
                        Job.status == "done")) == 1:
                    break
        else:
            raise AssertionError("DETECT_FACES never completed")

    with Session() as s:
        assert s.scalar(select(Video)).status == VideoStatus.READY.value, (
            "video should be READY as soon as its own detection finishes")
        cluster = s.scalar(select(FaceCluster))
        assert cluster is not None, (
            "the video's qualifying face group should be reviewable before recluster")
        assert cluster.status == ClusterStatus.UNREVIEWED.value
        assert s.scalar(select(func.count()).select_from(Job).where(
            Job.type == JobType.RECLUSTER.value, Job.status == "queued")) == 1, (
            "global recluster should still be pending as a maintenance pass")


def test_detect_faces_idempotent_on_rerun(tmp_path, monkeypatch):
    # re-running DETECT_FACES on a video must clear+re-detect (no duplicate-key
    # IntegrityError on uq_faces_natural, no failure) so a crashed/retried job recovers.
    from framewise.db.models import Job
    data = tmp_path / "data"
    monkeypatch.setattr("framewise.media.handlers.DATA_DIR", data)
    monkeypatch.setattr(FH, "DATA_DIR", data)
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    srcdir = tmp_path / "media"; srcdir.mkdir()
    _face_clip_long(srcdir / "face.mp4")
    with Session() as s:
        src = Source(label="m", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()
    _drain(eng)
    with Session() as s:
        vid = s.scalar(select(Video)).id
        n1 = s.scalar(select(func.count()).select_from(Face))
        face_ids = set(s.scalars(select(Face.id)))
        cluster_ids = set(s.scalars(select(FaceCluster.id)))
        person_ids = set(s.scalars(select(Person.id)))
    assert n1 >= 1
    assert cluster_ids
    with Session() as s:
        q.enqueue(s, JobType.DETECT_FACES, {"video_id": vid}); s.commit()
    _drain(eng)
    with Session() as s:
        n2 = s.scalar(select(func.count()).select_from(Face))
        assert n2 == n1
        assert set(s.scalars(select(Face.id))) == face_ids
        assert set(s.scalars(select(FaceCluster.id))) == cluster_ids
        assert set(s.scalars(select(Person.id))) == person_ids
        assert s.scalar(select(Video)).status == VideoStatus.READY.value
        assert s.scalar(select(func.count()).select_from(Job).where(Job.status == "failed")) == 0


def test_first_video_finishes_while_second_probe_is_still_queued(
    tmp_path,
    monkeypatch,
):
    data = tmp_path / "data"
    monkeypatch.setattr("framewise.media.handlers.DATA_DIR", data)
    monkeypatch.setattr(FH, "DATA_DIR", data)
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    srcdir = tmp_path / "media"
    srcdir.mkdir()
    _face_clip(srcdir / "a.mp4")
    _face_clip(srcdir / "b.mp4")
    with Session() as s:
        src = Source(label="depth-first", root_path=str(srcdir))
        s.add(src)
        s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id})
        s.commit()

    with eng.connect() as conn:
        for _ in range(20):
            assert run_once(conn, "w-depth-first")
            with Session() as s:
                ready = s.scalar(
                    select(Video).where(Video.status == VideoStatus.READY.value)
                )
                if ready is not None:
                    break
        else:
            raise AssertionError("no video reached READY")

    with Session() as s:
        queued_probe_video_ids = {
            json.loads(payload)["video_id"]
            for payload in s.scalars(
                select(Job.payload).where(
                    Job.type == JobType.PROBE.value,
                    Job.status == "queued",
                )
            )
        }
        assert queued_probe_video_ids, (
            "the first video should be reviewable before the probe backlog drains")
        assert ready.id not in queued_probe_video_ids
