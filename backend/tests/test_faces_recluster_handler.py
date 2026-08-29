import os
import shutil, subprocess
from pathlib import Path
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, Face, Person, Job
from framewise.contracts.enums import JobType, VideoStatus
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
import framewise.media.handlers  # noqa: F401
import framewise.faces.handlers as FH  # noqa: F401

FACES = Path(__file__).resolve().parents[2] / "fixtures" / "faces"


def _face_clip(dst, seconds=4):
    img = FACES / "personA_1.jpg"
    if not img.exists():
        import pytest; pytest.skip("face fixture missing")
    ff = shutil.which("ffmpeg")
    subprocess.run([ff, "-y", "-loop", "1", "-i", str(img), "-t", str(seconds),
                    "-r", "10", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-vf", "scale=640:640", str(dst)], check=True, capture_output=True)


def _drain(eng):
    with eng.connect() as conn:
        for _ in range(800):
            if not run_once(conn, "w1"):
                break


def test_detect_then_recluster_groups_faces(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setattr("framewise.media.handlers.DATA_DIR", data)
    monkeypatch.setattr(FH, "DATA_DIR", data)
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    srcdir = tmp_path / "media"; srcdir.mkdir()
    _face_clip(srcdir / "face.mp4", seconds=6)   # longer -> >=3 detection frames -> >=3 faces
    with Session() as s:
        src = Source(label="m", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()
    _drain(eng)
    with Session() as s:
        v = s.scalar(select(Video))
        assert v.status == VideoStatus.READY.value          # ready only after clustering
        nfaces = s.scalar(select(func.count()).select_from(Face))
        assert nfaces >= 3
        # the same face across frames clusters into one person
        assert s.scalar(select(func.count()).select_from(Person)) == 1
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id.is_not(None))) == nfaces
        assert s.scalar(select(func.count()).select_from(Job).where(Job.status == "failed")) == 0
