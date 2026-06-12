from datetime import datetime, timezone, timedelta
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Job
from framewise.contracts.enums import JobType, JobStatus, VideoStatus
from framewise.jobs.progress import compute_rates, SEED_RATES
import json

T0 = datetime(2026, 6, 12, 12, 0, 0, tzinfo=timezone.utc)


def _sf(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _job(s, typ, vid, secs, status=JobStatus.DONE):
    s.add(Job(type=typ.value, payload=json.dumps({"video_id": vid}), status=status.value,
              started_at=T0, finished_at=T0 + timedelta(seconds=secs))); s.flush()


def _video_with_frames(s, src_id, n_frames, dur=20.0):
    v = Video(source_id=src_id, abs_path=f"/v{n_frames}", content_hash=f"h{n_frames}",
              filename="v.mp4", duration=dur, status=VideoStatus.READY.value); s.add(v); s.flush()
    fr_src = Video  # noqa
    for i in range(n_frames):
        s.add(DetectionFrame(video_id=v.id, ts_seconds=float(i), image_sha=f"{v.id}-{i}"))
    s.flush(); return v


def test_compute_rates_cold_start_returns_seeds(tmp_path):
    with _sf(tmp_path)() as s:
        assert compute_rates(s) == {**SEED_RATES, "calibrated": False}


def test_compute_rates_uses_measured_detect_per_frame(tmp_path):
    with _sf(tmp_path)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = _video_with_frames(s, src.id, n_frames=10)
        _job(s, JobType.DETECT_FACES, v.id, secs=5.0)   # 5s / 10 frames = 0.5 s/frame
        s.commit()
        r = compute_rates(s)
        assert abs(r["detect_per_frame_s"] - 0.5) < 1e-6
        assert r["calibrated"] is True
