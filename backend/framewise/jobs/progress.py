"""Read-only scan progress + adaptive ETA. Pure functions over Job/Video/
DetectionFrame; recomputed each request (no persistence). No worker changes."""
import json
from datetime import datetime, timezone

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


def _as_utc(dt):
    """legacy database returns naive datetimes (tzinfo stripped on round-trip). Coerce to
    aware-UTC so subtraction against `datetime.now(timezone.utc)` is safe."""
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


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


# Per-video step chain (job-backed) + a derived CLUSTER step from Video.status.
_STEP_CHAIN = [
    ("PROBE", JobType.PROBE.value),
    ("THUMBNAIL", JobType.THUMBNAIL.value),
    ("SAMPLE_FRAMES", JobType.SAMPLE_FRAMES.value),
    ("DETECT_FACES", JobType.DETECT_FACES.value),
]
_JOB_STATE = {JobStatus.DONE.value: "done", JobStatus.RUNNING.value: "running",
              JobStatus.FAILED.value: "failed", JobStatus.QUEUED.value: "pending"}
_TOTAL_STEPS = len(_STEP_CHAIN) + 1   # + CLUSTER


def _est_frames(video_id: int, frames: dict[int, int], duration) -> int | None:
    n = frames.get(video_id)
    if n:
        return n
    if duration and duration > 0:
        return min(600, max(1, int(duration // 2)))
    return None


def _step_estimate_s(name: str, frames: int | None, rates: dict) -> float:
    if name == "PROBE":
        return rates["probe_s"]
    if name == "THUMBNAIL":
        return rates["thumbnail_s"]
    if name == "SAMPLE_FRAMES":
        return (frames or 1) * rates["sample_per_frame_s"]
    if name == "DETECT_FACES":
        return (frames or 1) * rates["detect_per_frame_s"]
    return rates["recluster_s"]   # CLUSTER


def _cluster_state(video) -> str:
    if video.status == VideoStatus.READY.value:
        return "done"
    if video.status == VideoStatus.CLUSTERING.value:
        return "running"
    if video.status == VideoStatus.FAILED.value:
        return "failed"
    return "pending"


def _recluster_durations(session: Session) -> dict[int, float]:
    """Per-video cluster time. RECLUSTER is a global job, but detect_faces enqueues
    it with payload {"reason": "video:<id>"}, so map the (latest done) one back to
    the video to surface a Cluster-step duration."""
    rows = session.execute(
        select(Job.payload, Job.started_at, Job.finished_at)
        .where(Job.type == JobType.RECLUSTER.value, Job.status == JobStatus.DONE.value,
               Job.started_at.is_not(None), Job.finished_at.is_not(None))
        .order_by(Job.id)).all()
    out: dict[int, float] = {}
    for payload, st, fin in rows:
        try:
            reason = json.loads(payload or "{}").get("reason", "")
        except (ValueError, TypeError):
            reason = ""
        if isinstance(reason, str) and reason.startswith("video:"):
            try:
                vid = int(reason.split(":", 1)[1])
            except ValueError:
                continue
            d = _dur_s(st, fin)
            if d is not None:
                out[vid] = d   # order_by id ⇒ latest recluster wins
    return out


def _video_progress(video, jobs_by_type: dict, frames: dict, rates: dict, now,
                    cluster_dur: float | None = None) -> dict:
    steps, running_elapsed = [], {}
    for name, jtype in _STEP_CHAIN:
        job = jobs_by_type.get(jtype)
        state = _JOB_STATE.get(job.status, "pending") if job else "pending"
        dur = _dur_s(job.started_at, job.finished_at) if (job and state == "done") else None
        if job and state == "running" and job.started_at:
            running_elapsed[name] = max(0.0, (now - _as_utc(job.started_at)).total_seconds())
        steps.append({"name": name, "state": state, "duration_s": dur})
    cstate = _cluster_state(video)
    steps.append({"name": "CLUSTER", "state": cstate,
                  "duration_s": cluster_dur if cstate == "done" else None})

    current = next((st["name"] for st in steps if st["state"] == "running"), None)
    nf = _est_frames(video.id, frames, video.duration)
    remaining = 0.0
    for st in steps:
        if st["state"] in ("done", "failed"):
            continue
        est = _step_estimate_s(st["name"], nf, rates)
        if st["state"] == "running":
            est = max(0.0, est - running_elapsed.get(st["name"], 0.0))
        remaining += est

    probe = jobs_by_type.get(JobType.PROBE.value)
    if video.status == VideoStatus.FAILED.value or (probe and probe.status == JobStatus.FAILED.value) \
            or (probe and probe.status == JobStatus.DONE.value and not video.duration):
        valid = False
    elif probe and probe.status == JobStatus.DONE.value and video.duration:
        valid = True
    else:
        valid = None   # not probed yet
    return {"id": video.id, "filename": video.filename, "valid": valid,
            "thumbnail_sha": video.thumbnail_sha,
            "container": video.container, "size": video.size,
            "duration": video.duration, "width": video.width, "height": video.height,
            "current_step": current, "eta_seconds": round(remaining),
            "steps": steps}


def build_progress_snapshot(session: Session) -> dict:
    rates = compute_rates(session)
    frames = _frame_counts(session)
    recluster_dur = _recluster_durations(session)
    now = datetime.now(timezone.utc)

    sources = session.execute(select(Source.id, Source.label)).all()
    # Recently added first — within each source the Processing page lists the
    # oldest videos first (id asc breaks ties from a same-batch discovery) so the
    # Processing page lists videos in the order the worker actually processes them
    # (claim_next is FIFO by job id, and detect jobs are enqueued in added order).
    videos = session.execute(
        select(Video).where(Video.deleted == False)  # noqa: E712
        .order_by(Video.added_at, Video.id)).scalars().all()
    jobs = session.execute(
        select(Job).where(Job.type.in_([jt for _, jt in _STEP_CHAIN]))).scalars().all()
    jobs_by_video: dict[int, dict] = {}
    for j in jobs:
        vid = _payload_vid(j.payload)
        if vid is not None:
            jobs_by_video.setdefault(vid, {})[j.type] = j   # last wins (idempotent re-runs)

    vids_by_source: dict[int, list] = {}
    for v in videos:
        vids_by_source.setdefault(v.source_id, []).append(v)

    out_sources, t_done = [], 0
    t_videos = t_invalid = t_inprog = t_pending = t_detected = 0
    t_done_steps = t_eta = 0
    for sid, label in sources:
        svids = vids_by_source.get(sid, [])
        vprog, invalid_files = [], []
        counts = {"discovered": len(svids), "valid": 0, "invalid": 0,
                  "pending": 0, "detected": 0, "done": 0}
        done_steps = 0
        for v in svids:
            vp = _video_progress(v, jobs_by_video.get(v.id, {}), frames, rates, now,
                                 recluster_dur.get(v.id))
            vprog.append(vp)
            done_steps += sum(1 for st in vp["steps"] if st["state"] == "done")
            if vp["valid"] is True:
                counts["valid"] += 1
            elif vp["valid"] is False:
                counts["invalid"] += 1
                invalid_files.append({"filename": v.filename, "reason": v.error or "invalid"})
            else:
                counts["pending"] += 1
            # Detection (per-video) is complete once the video reaches CLUSTERING;
            # READY additionally means the global cluster pass has run. Phase 1
            # counts `detected`, phase 2 counts `done`.
            if v.status in (VideoStatus.CLUSTERING.value, VideoStatus.READY.value):
                counts["detected"] += 1
            if v.status == VideoStatus.READY.value:
                counts["done"] += 1
            elif vp["current_step"] is not None:
                t_inprog += 1
        total_steps = _TOTAL_STEPS * max(1, len(svids))
        s_eta = sum(vp["eta_seconds"] for vp in vprog)
        out_sources.append({
            "id": sid, "label": label, "counts": counts,
            "percent_done": round(100 * done_steps / total_steps) if svids else 100,
            "eta_seconds": s_eta, "invalid_files": invalid_files, "videos": vprog})
        t_videos += len(svids); t_done += counts["done"]; t_invalid += counts["invalid"]
        t_pending += counts["pending"]; t_done_steps += done_steps; t_eta += s_eta
        t_detected += counts["detected"]

    # Phase 2 is "active" while the single coalesced global recluster is running.
    # Videos flip READY per-video at detect time (F17), so CLUSTERING is only a
    # transient/legacy state; the flag still surfaces the maintenance pass.
    clustering_active = session.execute(
        select(Job.id).where(Job.type == JobType.RECLUSTER.value,
                             Job.status == JobStatus.RUNNING.value).limit(1)).first() is not None

    grand_total_steps = _TOTAL_STEPS * max(1, t_videos)
    return {
        "updated_at": now.isoformat(),
        "rates": rates,
        "totals": {"sources": len(sources), "videos": t_videos, "done": t_done,
                   "in_progress": t_inprog, "pending": t_pending, "invalid": t_invalid,
                   # Two-phase progress: detection (per-video) vs clustering (global).
                   "detected": t_detected, "detect_total": t_videos - t_invalid,
                   "clustering_active": clustering_active,
                   "percent_done": round(100 * t_done_steps / grand_total_steps) if t_videos else 100,
                   "eta_seconds": t_eta},
        "sources": out_sources,
    }
