import os
from datetime import datetime, timezone, timedelta
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Job
from framewise.contracts.enums import JobType, JobStatus, VideoStatus
from framewise.jobs.progress import compute_rates, SEED_RATES
import json

T0 = datetime(2026, 6, 12, 12, 0, 0, tzinfo=timezone.utc)


def _sf(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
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


from framewise.jobs.progress import build_progress_snapshot


def _video(s, src_id, status, dur=20.0, err=None, name="v.mp4"):
    v = Video(source_id=src_id, abs_path=f"/{name}{status}", content_hash=f"h{name}{status}",
              filename=name, duration=dur, status=status.value, error=err); s.add(v); s.flush()
    return v


def test_snapshot_steps_validity_and_eta(tmp_path):
    with _sf(tmp_path)() as s:
        src = Source(label="Movies", root_path="/m"); s.add(src); s.flush()
        # one fully-done video (READY), all 4 jobs done
        done = _video(s, src.id, VideoStatus.READY, dur=20.0, name="done.mp4")
        for jt, secs in [(JobType.PROBE, 1), (JobType.THUMBNAIL, 1),
                         (JobType.SAMPLE_FRAMES, 3), (JobType.DETECT_FACES, 5)]:
            _job(s, jt, done.id, secs)
        for i in range(10):
            s.add(DetectionFrame(video_id=done.id, ts_seconds=float(i), image_sha=f"d{i}"))
        # one mid-flight video: probe+thumb done, detect running
        mid = _video(s, src.id, VideoStatus.DETECTING, dur=40.0, name="mid.mp4")
        _job(s, JobType.PROBE, mid.id, 1)
        _job(s, JobType.THUMBNAIL, mid.id, 1)
        _job(s, JobType.SAMPLE_FRAMES, mid.id, 3)
        _job(s, JobType.DETECT_FACES, mid.id, 0, status=JobStatus.RUNNING)
        # one invalid video: probe failed
        bad = _video(s, src.id, VideoStatus.FAILED, dur=None, err="no video stream", name="bad.mkv")
        _job(s, JobType.PROBE, bad.id, 0, status=JobStatus.FAILED)
        s.commit()

        snap = build_progress_snapshot(s)
        assert len(snap["sources"]) == 1
        source = snap["sources"][0]
        assert source["label"] == "Movies"
        assert source["counts"] == {"discovered": 3, "valid": 2, "invalid": 1,
                                    "pending": 0, "detected": 1, "done": 1}
        assert source["invalid_files"] == [{"filename": "bad.mkv", "reason": "no video stream"}]

        by_name = {v["filename"]: v for v in source["videos"]}
        # done video: all 5 steps done, eta 0, current_step None
        d = by_name["done.mp4"]
        assert [st["state"] for st in d["steps"]] == ["done", "done", "done", "done", "done"]
        assert d["current_step"] is None and d["eta_seconds"] == 0
        assert d["steps"][3]["duration_s"] == 5.0   # detect duration surfaced
        # mid video: detect running -> current_step DETECT_FACES, eta > 0
        m = by_name["mid.mp4"]
        assert m["current_step"] == "DETECT_FACES" and m["eta_seconds"] > 0
        # bad video: invalid
        assert by_name["bad.mkv"]["valid"] is False
        assert snap["totals"]["invalid"] == 1


def test_snapshot_two_phase_detect_and_cluster_totals(tmp_path):
    """Detection (per-video) and clustering (one global step) are reported as two
    distinct phases: `detected` counts videos whose detection finished (CLUSTERING
    or READY) so it climbs during the scan; `done`/clustered counts only READY."""
    with _sf(tmp_path)() as s:
        src = Source(label="Movies", root_path="/m"); s.add(src); s.flush()
        # ready: detection complete AND clustered
        ready = _video(s, src.id, VideoStatus.READY, name="ready.mp4")
        _job(s, JobType.PROBE, ready.id, 1)
        # clustering: detection complete, awaiting the global recluster
        clu = _video(s, src.id, VideoStatus.CLUSTERING, name="clustering.mp4")
        _job(s, JobType.PROBE, clu.id, 1)
        # detecting: still inside the detection phase
        det = _video(s, src.id, VideoStatus.DETECTING, name="detecting.mp4")
        _job(s, JobType.PROBE, det.id, 1)
        # invalid: probe failed -> excluded from detect_total
        bad = _video(s, src.id, VideoStatus.FAILED, dur=None, err="no video stream", name="bad.mkv")
        _job(s, JobType.PROBE, bad.id, 0, status=JobStatus.FAILED)
        # a global recluster currently running
        s.add(Job(type=JobType.RECLUSTER.value, payload=json.dumps({"reason": f"video:{clu.id}"}),
                  status=JobStatus.RUNNING.value, started_at=T0))
        s.commit()

        snap = build_progress_snapshot(s)
        t = snap["totals"]
        assert t["detected"] == 2          # ready + clustering = detection complete
        assert t["done"] == 1              # only ready is clustered
        assert t["detect_total"] == 3      # 4 videos - 1 invalid
        assert t["clustering_active"] is True
        assert snap["sources"][0]["counts"]["detected"] == 2


def test_snapshot_clustering_inactive_when_no_recluster_running(tmp_path):
    with _sf(tmp_path)() as s:
        src = Source(label="s", root_path="/m"); s.add(src); s.flush()
        v = _video(s, src.id, VideoStatus.CLUSTERING, name="c.mp4")
        _job(s, JobType.PROBE, v.id, 1)
        s.commit()
        t = build_progress_snapshot(s)["totals"]
        assert t["detected"] == 1 and t["done"] == 0
        assert t["clustering_active"] is False


def test_cluster_step_duration_from_recluster_job(tmp_path):
    with _sf(tmp_path)() as s:
        src = Source(label="s", root_path="/m"); s.add(src); s.flush()
        v = _video(s, src.id, VideoStatus.READY, dur=20.0, name="c.mp4")
        for jt, secs in [(JobType.PROBE, 1), (JobType.THUMBNAIL, 1),
                         (JobType.SAMPLE_FRAMES, 3), (JobType.DETECT_FACES, 5)]:
            _job(s, jt, v.id, secs)
        # global RECLUSTER job tagged back to this video via its reason payload
        s.add(Job(type=JobType.RECLUSTER.value, payload=json.dumps({"reason": f"video:{v.id}"}),
                  status=JobStatus.DONE.value, started_at=T0, finished_at=T0 + timedelta(seconds=4)))
        s.commit()
        steps = {st["name"]: st for st in
                 build_progress_snapshot(s)["sources"][0]["videos"][0]["steps"]}
        assert steps["CLUSTER"]["state"] == "done"
        assert steps["CLUSTER"]["duration_s"] == 4.0


def test_snapshot_orders_videos_in_processing_order(tmp_path):
    with _sf(tmp_path)() as s:
        src = Source(label="s", root_path="/m"); s.add(src); s.flush()
        # Created oldest -> newest. The worker processes oldest-first (FIFO by
        # job id == discovery/added order), so the Processing page lists videos
        # oldest-first to match the order it's actually working through them.
        for i, name in enumerate(["old.mp4", "mid.mp4", "new.mp4"]):
            v = _video(s, src.id, VideoStatus.READY, name=name)
            v.added_at = T0 + timedelta(minutes=i)
        s.commit()
        order = [v["filename"] for v in build_progress_snapshot(s)["sources"][0]["videos"]]
        assert order == ["old.mp4", "mid.mp4", "new.mp4"]
