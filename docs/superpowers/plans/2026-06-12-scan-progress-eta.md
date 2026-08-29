# Scan Progress & ETA — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A dedicated **Processing** screen showing, per source and per video, file validity, a live progress bar, the current step, a per-step duration timeline, and an adaptive ETA that self-corrects from the run's measured timings.

**Architecture:** A read-only progress layer over the existing pipeline (no worker changes). A pure `build_progress_snapshot(session)` reads `Job` timings + `Video` + `DetectionFrame`, computes adaptive rates and ETAs, and is exposed at `GET /api/progress`, polled ~1.5 s by a new React screen.

**Tech Stack:** FastAPI + SQLAlchemy 2.x + pytest; React 19 + react-router + TanStack Query + Tailwind/shadcn + MSW/Vitest. No new deps. Spec: [docs/superpowers/specs/2026-06-12-scan-progress-eta-design.md](../specs/2026-06-12-scan-progress-eta-design.md).

**Verified facts:** Per-video job chain `PROBE→THUMBNAIL→SAMPLE_FRAMES→DETECT_FACES` (+ global `RECLUSTER`); `JobStatus` = queued/running/done/failed; `VideoStatus` = pending/probing/thumbnailing/sampling/detecting/clustering/ready/failed; detection-frame count = `min(600, max(1, floor(duration/2)))`, exact = `DetectionFrame` row count after sampling; `Job.payload` is JSON carrying `video_id`. Routers registered in `api/app.py` via `app.include_router(<mod>.router, prefix="/api")`. Run tests: `cd backend && . .venv/bin/activate && pytest tests/<f>::<t> -v`; frontend `cd frontend && npx vitest run <path>`.

---

## File Structure

| File | Responsibility | Action |
|---|---|---|
| `backend/framewise/jobs/progress.py` | `SEED_RATES`, `compute_rates`, `build_progress_snapshot` (pure) | Create |
| `backend/framewise/api/routers/progress.py` | `GET /api/progress` | Create |
| `backend/framewise/api/app.py` | register progress router | Modify |
| `backend/tests/test_jobs_progress.py` | rates + snapshot unit tests | Create |
| `backend/tests/test_api_progress.py` | endpoint test | Create |
| `frontend/src/lib/api/models.ts` | `ProgressSnapshot` types | Modify |
| `frontend/src/lib/api/client.ts` | `fetchProgress()` | Modify |
| `frontend/src/hooks/queries/progress.ts` | `useProgress()` (1.5 s) | Create |
| `frontend/src/components/VideoStepTimeline.tsx` | per-video step timeline | Create |
| `frontend/src/components/SourceProgressCard.tsx` | per-source bar + ETA + invalid list | Create |
| `frontend/src/app/Processing.tsx` | the screen | Create |
| `frontend/src/app/routes.tsx` | `/processing` route | Modify |
| `frontend/src/app/Shell.tsx` | nav entry | Modify |
| `frontend/src/components/__tests__/Processing.test.tsx` | render test | Create |

---

## Task 1: Adaptive rate computation

**Files:** Create `backend/framewise/jobs/progress.py`; Create `backend/tests/test_jobs_progress.py`

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_jobs_progress.py
from datetime import datetime, timezone, timedelta
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Job
from framewise.contracts.enums import JobType, JobStatus, VideoStatus
from framewise.jobs.progress import compute_rates, SEED_RATES
import json

T0 = datetime(2026, 6, 12, 12, 0, 0, tzinfo=timezone.utc)


def _sf(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_jobs_progress.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'framewise.jobs.progress'`.

- [ ] **Step 3: Create `progress.py` (rates only)**

```python
# backend/framewise/jobs/progress.py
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_jobs_progress.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/jobs/progress.py backend/tests/test_jobs_progress.py
git commit -m "feat(progress): adaptive per-step rate computation"
```

---

## Task 2: Progress snapshot (validity + steps + ETA)

**Files:** Modify `backend/framewise/jobs/progress.py`; Modify `backend/tests/test_jobs_progress.py`

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_jobs_progress.py`:

```python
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
                                    "pending": 0, "done": 1}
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_jobs_progress.py::test_snapshot_steps_validity_and_eta -v`
Expected: FAIL with `ImportError: cannot import name 'build_progress_snapshot'`.

- [ ] **Step 3: Add the snapshot builder to `progress.py`**

Append to `backend/framewise/jobs/progress.py`:

```python
from datetime import datetime, timezone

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


def _video_progress(video, jobs_by_type: dict, frames: dict, rates: dict, now) -> dict:
    steps, running_elapsed = [], {}
    for name, jtype in _STEP_CHAIN:
        job = jobs_by_type.get(jtype)
        state = _JOB_STATE.get(job.status, "pending") if job else "pending"
        dur = _dur_s(job.started_at, job.finished_at) if (job and state == "done") else None
        if job and state == "running" and job.started_at:
            running_elapsed[name] = max(0.0, (now - job.started_at).total_seconds())
        steps.append({"name": name, "state": state, "duration_s": dur})
    steps.append({"name": "CLUSTER", "state": _cluster_state(video), "duration_s": None})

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
            "current_step": current, "eta_seconds": round(remaining),
            "steps": steps}


def build_progress_snapshot(session: Session) -> dict:
    rates = compute_rates(session)
    frames = _frame_counts(session)
    now = datetime.now(timezone.utc)

    sources = session.execute(select(Source.id, Source.label)).all()
    videos = session.execute(
        select(Video).where(Video.deleted == False)).scalars().all()  # noqa: E712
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
    t_videos = t_invalid = t_inprog = t_pending = 0
    t_done_steps = t_eta = 0
    for sid, label in sources:
        svids = vids_by_source.get(sid, [])
        vprog, invalid_files = [], []
        counts = {"discovered": len(svids), "valid": 0, "invalid": 0, "pending": 0, "done": 0}
        done_steps = 0
        for v in svids:
            vp = _video_progress(v, jobs_by_video.get(v.id, {}), frames, rates, now)
            vprog.append(vp)
            done_steps += sum(1 for st in vp["steps"] if st["state"] == "done")
            if vp["valid"] is True:
                counts["valid"] += 1
            elif vp["valid"] is False:
                counts["invalid"] += 1
                invalid_files.append({"filename": v.filename, "reason": v.error or "invalid"})
            else:
                counts["pending"] += 1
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

    grand_total_steps = _TOTAL_STEPS * max(1, t_videos)
    return {
        "updated_at": now.isoformat(),
        "rates": rates,
        "totals": {"sources": len(sources), "videos": t_videos, "done": t_done,
                   "in_progress": t_inprog, "pending": t_pending, "invalid": t_invalid,
                   "percent_done": round(100 * t_done_steps / grand_total_steps) if t_videos else 100,
                   "eta_seconds": t_eta},
        "sources": out_sources,
    }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_jobs_progress.py -v`
Expected: PASS (3 tests). If `Video` lacks a `deleted` column in this schema, drop the `.where(Video.deleted == False)` filter (verify against `db/models.py`).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/jobs/progress.py backend/tests/test_jobs_progress.py
git commit -m "feat(progress): snapshot with validity, per-video steps + adaptive ETA"
```

---

## Task 3: `GET /api/progress` endpoint

**Files:** Create `backend/framewise/api/routers/progress.py`; Modify `backend/framewise/api/app.py`; Create `backend/tests/test_api_progress.py`

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_api_progress.py
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    with eng.begin() as c:
        c.execute(Source.__table__.insert().values(label="Movies", root_path="/m"))
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False)


def test_progress_endpoint(monkeypatch, tmp_path):
    r = _client(monkeypatch, tmp_path).get("/api/progress")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    data = body["data"]
    assert "rates" in data and "calibrated" in data["rates"]
    assert "totals" in data and "eta_seconds" in data["totals"]
    assert isinstance(data["sources"], list) and data["sources"][0]["label"] == "Movies"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_api_progress.py -v`
Expected: FAIL (404 — route not registered).

- [ ] **Step 3: Create the router + register it**

```python
# backend/framewise/api/routers/progress.py
"""Scan progress + adaptive ETA snapshot. Read-only; safe to poll."""
from fastapi import APIRouter

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok
from framewise.db.session import make_session_factory
from framewise.jobs.progress import build_progress_snapshot

router = APIRouter()


@router.get("/progress")
def progress() -> dict:
    with make_session_factory(get_engine())() as s:
        return ok(build_progress_snapshot(s))
```

In `backend/framewise/api/app.py`, after the `system_router` include, add:

```python
    from framewise.api.routers import progress as progress_router
    app.include_router(progress_router.router, prefix="/api")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_api_progress.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/api/routers/progress.py backend/framewise/api/app.py backend/tests/test_api_progress.py
git commit -m "feat(api): GET /api/progress endpoint"
```

---

## Task 4: Frontend data layer (model + client + hook)

**Files:** Modify `frontend/src/lib/api/models.ts`; Modify `frontend/src/lib/api/client.ts`; Create `frontend/src/hooks/queries/progress.ts`

- [ ] **Step 1: Add the types to `models.ts`**

Append:

```typescript
export interface ProgressStep {
  name: "PROBE" | "THUMBNAIL" | "SAMPLE_FRAMES" | "DETECT_FACES" | "CLUSTER";
  state: "done" | "running" | "pending" | "failed";
  duration_s: number | null;
}
export interface ProgressVideo {
  id: number;
  filename: string;
  valid: boolean | null;
  current_step: string | null;
  eta_seconds: number;
  steps: ProgressStep[];
}
export interface ProgressSource {
  id: number;
  label: string;
  counts: { discovered: number; valid: number; invalid: number; pending: number; done: number };
  percent_done: number;
  eta_seconds: number;
  invalid_files: { filename: string; reason: string }[];
  videos: ProgressVideo[];
}
export interface ProgressSnapshot {
  updated_at: string;
  rates: { detect_per_frame_s: number; sample_per_frame_s: number; probe_s: number;
           thumbnail_s: number; recluster_s: number; calibrated: boolean };
  totals: { sources: number; videos: number; done: number; in_progress: number;
            pending: number; invalid: number; percent_done: number; eta_seconds: number };
  sources: ProgressSource[];
}
```

- [ ] **Step 2: Add `fetchProgress` to `client.ts`**

Mirror the existing `fetchHardware` (envelope-unwrapping `apiGet`). Add:

```typescript
import type { ProgressSnapshot } from "./models";
// ...
export function fetchProgress(): Promise<ProgressSnapshot> {
  return apiGet<ProgressSnapshot>("/progress");
}
```

(If `ProgressSnapshot` is already imported via a shared `import type {...}` line, add it there instead of a new import.)

- [ ] **Step 3: Create the hook**

```typescript
// frontend/src/hooks/queries/progress.ts
import { useQuery } from "@tanstack/react-query";
import { fetchProgress } from "../../lib/api/client";

export const progressKeys = { snapshot: ["system", "progress"] as const };

export function useProgress() {
  return useQuery({
    queryKey: progressKeys.snapshot,
    queryFn: fetchProgress,
    refetchInterval: 1500,
  });
}
```

- [ ] **Step 4: Typecheck**

Run: `cd frontend && npx tsc --noEmit`
Expected: exit 0.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/api/models.ts frontend/src/lib/api/client.ts frontend/src/hooks/queries/progress.ts
git commit -m "feat(progress-ui): progress types, client, useProgress hook"
```

---

## Task 5: Processing screen + components + route + nav

**Files:** Create `frontend/src/components/VideoStepTimeline.tsx`, `frontend/src/components/SourceProgressCard.tsx`, `frontend/src/app/Processing.tsx`; Modify `frontend/src/app/routes.tsx`, `frontend/src/app/Shell.tsx`

- [ ] **Step 1: Create `VideoStepTimeline.tsx`**

```tsx
// frontend/src/components/VideoStepTimeline.tsx
import type { ProgressVideo } from "../lib/api/models";

const STATE_CLASS: Record<string, string> = {
  done: "bg-brand text-white",
  running: "bg-amber-500 text-white animate-pulse",
  failed: "bg-red-600 text-white",
  pending: "bg-muted text-muted-foreground",
};
const fmt = (s: number) => (s < 60 ? `${Math.round(s)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`);

export function VideoStepTimeline({ video }: { video: ProgressVideo }) {
  return (
    <div className="flex items-center gap-3 py-1.5">
      <span className="w-48 truncate text-sm" title={video.filename}>{video.filename}</span>
      <div className="flex flex-1 flex-wrap gap-1">
        {video.steps.map((st) => (
          <span key={st.name}
                className={`rounded px-2 py-0.5 text-[11px] ${STATE_CLASS[st.state] ?? STATE_CLASS.pending}`}>
            {st.name.replace("_", " ").toLowerCase()}
            {st.duration_s != null ? ` ${fmt(st.duration_s)}` : ""}
          </span>
        ))}
      </div>
      <span className="w-20 text-right text-xs text-muted-foreground">
        {video.current_step ? `~${fmt(video.eta_seconds)} left` : video.valid === false ? "invalid" : ""}
      </span>
    </div>
  );
}
```

- [ ] **Step 2: Create `SourceProgressCard.tsx`**

```tsx
// frontend/src/components/SourceProgressCard.tsx
import { useState } from "react";
import type { ProgressSource } from "../lib/api/models";
import { VideoStepTimeline } from "./VideoStepTimeline";

const fmt = (s: number) => (s <= 0 ? "done" : s < 60 ? `~${Math.round(s)}s left`
  : `~${Math.floor(s / 60)}m ${Math.round(s % 60)}s left`);

export function SourceProgressCard({ source }: { source: ProgressSource }) {
  const [open, setOpen] = useState(true);
  const c = source.counts;
  return (
    <div className="rounded-lg border bg-card p-4">
      <div className="flex items-center justify-between">
        <button className="font-medium" onClick={() => setOpen((v) => !v)}>{source.label}</button>
        <span className="text-sm text-muted-foreground">
          {c.done}/{c.discovered} done · {c.invalid} invalid · {fmt(source.eta_seconds)}
        </span>
      </div>
      <div className="mt-2 h-2 w-full overflow-hidden rounded bg-muted">
        <div className="h-full bg-brand transition-[width]" style={{ width: `${source.percent_done}%` }} />
      </div>
      {source.invalid_files.length > 0 && (
        <ul className="mt-2 text-xs text-red-500">
          {source.invalid_files.map((f) => <li key={f.filename}>⚠ {f.filename} — {f.reason}</li>)}
        </ul>
      )}
      {open && (
        <div className="mt-3 divide-y divide-border">
          {source.videos.map((v) => <VideoStepTimeline key={v.id} video={v} />)}
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 3: Create `Processing.tsx`**

```tsx
// frontend/src/app/Processing.tsx
import { useProgress } from "../hooks/queries/progress";
import { SourceProgressCard } from "../components/SourceProgressCard";

export default function Processing() {
  const { data, isLoading } = useProgress();
  if (isLoading || !data) return <div className="p-6 text-muted-foreground">Loading…</div>;
  const t = data.totals;
  const active = data.sources.some((s) => s.videos.some((v) => v.current_step));
  return (
    <div className="space-y-4 p-6">
      <div className="flex items-baseline justify-between">
        <h1 className="text-xl font-semibold">Processing</h1>
        <span className="text-sm text-muted-foreground">
          {t.done}/{t.videos} videos · {t.invalid} invalid
          {!data.rates.calibrated && active ? " · estimating…" : ""}
          {active ? ` · ~${Math.max(0, Math.round(t.eta_seconds / 60))}m left` : " · idle"}
        </span>
      </div>
      {data.sources.length === 0
        ? <div className="text-muted-foreground">No sources yet.</div>
        : data.sources.map((s) => <SourceProgressCard key={s.id} source={s} />)}
    </div>
  );
}
```

- [ ] **Step 4: Wire route + nav**

In `frontend/src/app/routes.tsx`, follow the existing route entries and add a `/processing` route rendering `Processing` (lazy or direct import, matching the file's pattern). In `frontend/src/app/Shell.tsx`, add next to the Activity nav link:

```tsx
<NavLink to="/processing" className={link}>Processing</NavLink>
```

- [ ] **Step 5: Typecheck + build**

Run: `cd frontend && npx tsc --noEmit`
Expected: exit 0. (Match `routes.tsx`'s import style — if it lazy-imports screens, use `lazy(() => import("./Processing"))`.)

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/VideoStepTimeline.tsx frontend/src/components/SourceProgressCard.tsx frontend/src/app/Processing.tsx frontend/src/app/routes.tsx frontend/src/app/Shell.tsx
git commit -m "feat(progress-ui): Processing screen with per-source/video progress + ETA"
```

---

## Task 6: Frontend render test

**Files:** Create `frontend/src/components/__tests__/Processing.test.tsx`; Modify `frontend/src/mocks/handlers.ts`

- [ ] **Step 1: Add a default MSW handler for `/api/progress`**

In `frontend/src/mocks/handlers.ts`, add a handler returning an envelope `{ok:true,data:{...}}` matching `ProgressSnapshot` with one source, one running video (current_step `DETECT_FACES`) and one invalid file. Follow the existing handler style in that file.

- [ ] **Step 2: Write the render test**

```tsx
// frontend/src/components/__tests__/Processing.test.tsx
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import Processing from "../../app/Processing";

function renderWithClient(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

test("renders source progress, a step timeline, and invalid files", async () => {
  server.use(http.get("*/api/progress", () => HttpResponse.json({
    ok: true, data: {
      updated_at: "2026-06-12T12:00:00Z",
      rates: { detect_per_frame_s: 0.4, sample_per_frame_s: 0.3, probe_s: 1, thumbnail_s: 1, recluster_s: 2, calibrated: true },
      totals: { sources: 1, videos: 2, done: 0, in_progress: 1, pending: 0, invalid: 1, percent_done: 30, eta_seconds: 90 },
      sources: [{ id: 1, label: "Movies",
        counts: { discovered: 2, valid: 1, invalid: 1, pending: 0, done: 0 },
        percent_done: 30, eta_seconds: 90,
        invalid_files: [{ filename: "bad.mkv", reason: "no video stream" }],
        videos: [{ id: 1, filename: "mid.mp4", valid: true, current_step: "DETECT_FACES", eta_seconds: 90,
          steps: [{ name: "PROBE", state: "done", duration_s: 1 }, { name: "DETECT_FACES", state: "running", duration_s: null }] }] }],
    },
  })));
  renderWithClient(<Processing />);
  expect(await screen.findByText("Movies")).toBeInTheDocument();
  expect(await screen.findByText("mid.mp4")).toBeInTheDocument();
  expect(screen.getByText(/bad\.mkv/)).toBeInTheDocument();
  expect(screen.getByText(/left/)).toBeInTheDocument();
});
```

(Adjust imports — `server`/`http` paths and the `mocks/server` location — to match the existing test files, e.g. `Settings.test.tsx`.)

- [ ] **Step 3: Run test**

Run: `cd frontend && npx vitest run src/components/__tests__/Processing.test.tsx`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/components/__tests__/Processing.test.tsx frontend/src/mocks/handlers.ts
git commit -m "test(progress-ui): Processing render test"
```

---

## Task 7: Full gate

- [ ] **Step 1: Backend suite** — `cd backend && . .venv/bin/activate && pytest -q` → all pass.
- [ ] **Step 2: Frontend suite** — `cd frontend && npx vitest run` → all pass; `npx tsc --noEmit` clean.
- [ ] **Step 3: phase0** — `make phase0` → `PHASE 0 DoD: all gates green`.
- [ ] **Step 4: Commit any fixups** — `git add -A && git commit -m "chore: scan progress — gates green"`.

---

## Self-Review (plan author)

- **Spec coverage:** validity §4 → Task 2 (`valid`, `invalid_files`); adaptive rates §5.1 → Task 1; per-video remaining §5.2 + per-source/total ETA §5.3 → Task 2; snapshot shape §6 → Task 2 + Task 4 types; endpoint → Task 3; Processing screen §7 (per-source bar+ETA, per-video step timeline w/ durations, invalid list, live 1.5 s) → Tasks 4–6; testing §8 → Tasks 1,2,3,6,7.
- **Placeholder scan:** none — backend code complete; frontend code complete with two explicitly-flagged "match the existing pattern" wiring points (routes import style, MSW import paths) that are conventions, not logic gaps.
- **Type consistency:** `compute_rates`→`build_progress_snapshot` keys match the `ProgressSnapshot` TS types (rates/totals/sources/videos/steps fields identical); `eta_seconds` is rounded int everywhere; step `state` ∈ {done,running,pending,failed} in both BE and FE.
- **Verify-at-build flags:** confirm `Video.deleted` exists (Task 2 Step 4 note); match `routes.tsx` import style (Task 5); match MSW server import path (Task 6).
