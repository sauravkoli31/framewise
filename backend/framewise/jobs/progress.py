"""Read-only scan progress + adaptive ETA. Pure functions over Job/Video/
DetectionFrame; recomputed each request (no persistence). No worker changes."""
import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from framewise.contracts.enums import JobStatus, JobType, VideoStatus
from framewise.db.models import DetectionFrame, Job, Source, Video

# Seed rates (seconds) used until the run measures its own; only affect the first
# estimate, then rates reflect the real machine/accelerator.
SEED_RATES = {
    "probe_s": 1.5,
    "thumbnail_s": 1.0,
    "sample_per_frame_s": 0.35,
    "detect_per_frame_s": 0.5,
    "recluster_s": 2.0,
}


def _payload_vid(payload: str | None) -> int | None:
    try:
        return json.loads(payload or "{}").get("video_id")
    except (ValueError, TypeError):
        return None


def _dur_s(started, finished) -> float | None:
    if started and finished:
        return max(0.0, (finished - started).total_seconds())
    return None


def _frame_counts(session: Session) -> dict[int, int]:
    return {vid: n for vid, n in session.execute(
        select(DetectionFrame.video_id, func.count())
        .group_by(DetectionFrame.video_id)).all()}


def compute_rates(session: Session) -> dict:
    """Per-step rates averaged over this run's completed jobs; seeds as fallback.
    `calibrated` is True once at least one DETECT_FACES job has measured frames."""
    frames = _frame_counts(session)
    rows = session.execute(
        select(Job.type, Job.payload, Job.started_at, Job.finished_at)
        .where(Job.status == JobStatus.DONE.value,
               Job.started_at.is_not(None), Job.finished_at.is_not(None))).all()
    det_s = det_n = smp_s = smp_n = 0.0
    pr_s = pr_n = th_s = th_n = rc_s = rc_n = 0.0
    for typ, payload, st, fin in rows:
        dur = _dur_s(st, fin) or 0.0
        nf = frames.get(_payload_vid(payload), 0)
        if typ == JobType.DETECT_FACES.value and nf:
            det_s += dur; det_n += nf
        elif typ == JobType.SAMPLE_FRAMES.value and nf:
            smp_s += dur; smp_n += nf
        elif typ == JobType.PROBE.value:
            pr_s += dur; pr_n += 1
        elif typ == JobType.THUMBNAIL.value:
            th_s += dur; th_n += 1
        elif typ == JobType.RECLUSTER.value:
            rc_s += dur; rc_n += 1

    def rate(num, den, seed):
        return (num / den) if den else seed

    return {
        "detect_per_frame_s": rate(det_s, det_n, SEED_RATES["detect_per_frame_s"]),
        "sample_per_frame_s": rate(smp_s, smp_n, SEED_RATES["sample_per_frame_s"]),
        "probe_s": rate(pr_s, pr_n, SEED_RATES["probe_s"]),
        "thumbnail_s": rate(th_s, th_n, SEED_RATES["thumbnail_s"]),
        "recluster_s": rate(rc_s, rc_n, SEED_RATES["recluster_s"]),
        "calibrated": bool(det_n),
    }
