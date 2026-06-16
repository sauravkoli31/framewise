# Distinct-Face Crops Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Store one face crop per *distinct face* per video (not one per detection) — `detect_faces` embeds every face but saves only a representative crop per within-video face group, with all Face rows sharing their group's `crop_sha`.

**Architecture:** A pure helper `select_video_face_reps` (in `faces/cluster.py`) groups a video's detections by embedding (`greedy_threshold_labels`, `min_cluster_size=1`) and picks one representative detection per group. `detect_faces` is rewritten to: detect+embed all frames → collect detections in memory → group → save ONE crop per group → insert all Face rows (all embeddings kept) with the shared per-group `crop_sha`. No new job; clustering, detection frames, and embeddings are unchanged.

**Tech Stack:** Python 3.12, numpy, SQLAlchemy 2, OpenCV (cv2), pytest 9.x.

**Spec:** `docs/superpowers/specs/2026-06-16-distinct-face-crops-design.md`.

---

## Conventions

- Backend tests run from `backend/` with the uv-managed venv (no pip): `/Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend/.venv/bin/python -m pytest -q tests/<file>`. pytest 9.x — exit code authoritative.
- Commits PLAIN — no co-author / AI-attribution footer.
- `select_video_face_reps` is **pure** (no DB, no images) so it unit-tests trivially; `detect_faces` does the I/O.

---

## File Structure

- `backend/framewise/faces/cluster.py` (modify) — add `select_video_face_reps`.
- `backend/framewise/faces/handlers.py` (modify) — rewrite `detect_faces` body.
- `backend/tests/test_select_video_face_reps.py` (new) — pure-function unit tests.
- `backend/tests/test_faces_handlers.py` (modify) — add the crop-dedup e2e assertion.

---

## Task 1: `select_video_face_reps` pure helper

**Files:**
- Modify: `backend/framewise/faces/cluster.py`
- Test: `backend/tests/test_select_video_face_reps.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_select_video_face_reps.py`:
```python
import numpy as np
from framewise.faces.cluster import select_video_face_reps


def _unit(i, dim=512):
    v = np.zeros(dim, dtype=np.float32); v[i] = 1.0
    return v


def test_groups_distinct_faces_and_picks_highest_score_rep():
    # 3 detections of face A (indices 0,1,2) + 1 of face B (index 3).
    embs = [_unit(0), _unit(0), _unit(0), _unit(1)]
    scores = [0.7, 0.95, 0.8, 0.9]      # A's best is index 1
    flags = [0, 0, 0, 0]
    labels, reps = select_video_face_reps(embs, scores, flags)
    # two groups; A's three detections share one label, B its own
    assert labels[0] == labels[1] == labels[2]
    assert labels[3] != labels[0]
    assert len(reps) == 2
    assert reps[labels[0]] == 1          # highest det_score among A
    assert reps[labels[3]] == 3


def test_singleton_face_still_gets_a_group_and_rep():
    embs = [_unit(0)]
    labels, reps = select_video_face_reps(embs, [0.9], [0])
    assert len(set(labels)) == 1 and len(reps) == 1 and reps[labels[0]] == 0


def test_rep_prefers_quality_passing_then_falls_back():
    # One group (all face A). Highest score (idx 1) is low-quality; the rep must
    # be the best QUALITY-PASSING member (idx 2), not the highest-score one.
    embs = [_unit(0), _unit(0), _unit(0)]
    scores = [0.6, 0.99, 0.8]
    flags = [0, 4, 0]                    # idx 1 fails quality (flags != 0)
    labels, reps = select_video_face_reps(embs, scores, flags)
    assert reps[labels[0]] == 2
    # if NO member passes quality, fall back to highest score overall
    labels2, reps2 = select_video_face_reps(embs, scores, [4, 4, 4])
    assert reps2[labels2[0]] == 1


def test_empty():
    labels, reps = select_video_face_reps([], [], [])
    assert labels == [] and reps == {}
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_select_video_face_reps.py`
Expected: FAIL with `ImportError: cannot import name 'select_video_face_reps'`.

- [ ] **Step 3: Add the helper to `cluster.py`**

Add to `backend/framewise/faces/cluster.py` (after the imports; `np`, `greedy_threshold_labels`, and `cfg` are already imported):
```python
def select_video_face_reps(embeddings, det_scores, quality_flags,
                           *, threshold: float = cfg.CLUSTER_COS):
    """Group a video's face detections into distinct faces and pick one
    representative detection per group (the single crop to keep for that face).

    `embeddings`: list of L2-normalized float32[512]; `det_scores`: list[float];
    `quality_flags`: list[int] (0 == passing). Returns `(labels, reps)`:
    `labels[i]` is the group of detection i (every detection is grouped —
    min_cluster_size=1, no noise), and `reps[label]` is the index of that
    group's representative = highest det_score among quality_flags==0 members,
    else highest det_score overall."""
    n = len(embeddings)
    if n == 0:
        return [], {}
    mat = np.asarray(embeddings, dtype=np.float32)
    labels = greedy_threshold_labels(mat, threshold=threshold, min_cluster_size=1)
    reps: dict[int, int] = {}
    for g in set(labels):
        members = [i for i, lb in enumerate(labels) if lb == g]
        passing = [i for i in members if quality_flags[i] == 0]
        pool = passing or members
        reps[g] = max(pool, key=lambda i: det_scores[i])
    return labels, reps
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_select_video_face_reps.py`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/cluster.py backend/tests/test_select_video_face_reps.py
git commit -m "feat(faces): select_video_face_reps (group detections + pick one rep per distinct face)"
```

---

## Task 2: Rewrite `detect_faces` to save one crop per distinct face

**Files:**
- Modify: `backend/framewise/faces/handlers.py` (`detect_faces`, lines 38–87)
- Test: `backend/tests/test_faces_handlers.py` (add crop-dedup assertion)

- [ ] **Step 1: Baseline**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_faces_handlers.py tests/test_pipeline_integration.py`
Expected: PASS. If not, STOP / report BLOCKED.

- [ ] **Step 2: Rewrite the `detect_faces` body**

In `backend/framewise/faces/handlers.py`, replace the `detect_faces` function body (keep the `@register(JobType.DETECT_FACES)` decorator and signature). New body:
```python
@register(JobType.DETECT_FACES)
def detect_faces(payload: dict, ctx: dict) -> None:
    with _video_txn(ctx, payload["video_id"]) as (s, v):
        # Idempotent under retry: clear any partial faces first.
        s.execute(delete(Face).where(Face.video_id == v.id))
        frames = list(s.scalars(
            select(DetectionFrame).where(DetectionFrame.video_id == v.id)))
        cfg_ml = resolve_ml_config(s)
        backend = backend_for(cfg_ml)

        # 1. Detect + embed every frame; COLLECT detections (do not crop/store yet).
        dets: list[dict] = []
        for start in range(0, len(frames), cfg_ml.batch_size):
            chunk = frames[start:start + cfg_ml.batch_size]
            images, used = [], []
            for fr in chunk:
                img = cv2.imread(str(artifact_path(DATA_DIR, ArtifactKind.DETECTION, fr.image_sha)))
                if img is None:
                    continue
                images.append(img); used.append(fr)
            for fr, faces in zip(used, backend.process_frames(images)):
                for idx, r in enumerate(faces):
                    dets.append({"frame_id": fr.id, "det_index": idx, "bbox": r.bbox,
                                 "det_score": float(r.det_score), "flags": int(r.flags),
                                 "embedding": r.embedding, "aligned": r.aligned})

        # 2. Group within-video into distinct faces; pick one rep per group.
        from framewise.faces.cluster import select_video_face_reps, assign_online
        face_count = 0
        if dets:
            labels, reps = select_video_face_reps(
                [d["embedding"] for d in dets],
                [d["det_score"] for d in dets],
                [d["flags"] for d in dets])
            # 3. Save ONE crop per group (the representative's aligned face).
            rep_sha: dict[int, str] = {}
            for g, ri in reps.items():
                ok, buf = cv2.imencode(".jpg", dets[ri]["aligned"])
                if ok:
                    rep_sha[g] = save_image_bytes(DATA_DIR, ArtifactKind.CROP, buf.tobytes())
            # 4. Insert all Face rows (all embeddings) sharing their group's crop.
            for i, d in enumerate(dets):
                sha = rep_sha.get(labels[i])
                if sha is None:        # rep crop failed to encode (rare) — skip the group
                    continue
                s.add(Face(
                    video_id=v.id, frame_id=d["frame_id"], det_index=d["det_index"],
                    bbox=json.dumps([float(x) for x in d["bbox"]]),
                    det_score=d["det_score"], crop_sha=sha,
                    embedding=pack_embedding(d["embedding"]),
                    quality_flags=d["flags"], aligned=True))
                face_count += 1

        # Tail unchanged: online assign, then hand off to the coalesced recluster.
        assign_online(s, v.id)
        v.status = VideoStatus.CLUSTERING.value
        from framewise.jobs import queue as q
        q.enqueue_coalesced(s, JobType.RECLUSTER, {"reason": f"video:{v.id}"}, priority=50)
    log_event(ctx["conn"], "detect_faces", f"detected {face_count} face(s)",
              job_id=ctx.get("job_id"), video_id=payload.get("video_id"))
```
(`assign_online` is now imported in the grouping block; remove the old `from framewise.faces.cluster import assign_online` line that was lower in the original body if it remains.)

- [ ] **Step 3: Add the crop-dedup e2e assertion**

In `backend/tests/test_faces_handlers.py`, find the existing test that runs `detect_faces` end-to-end on a multi-detection clip (the file's primary detect e2e — it builds a video with `detection_frames` and runs the handler). Model a new test on its exact setup and add these assertions after detection completes (querying the test's session `s` / engine):
```python
    from framewise.db.models import Face
    rows = list(s.scalars(select(Face).where(Face.video_id == v.id)))
    assert len(rows) >= 2                                   # multiple detections stored
    crop_shas = {f.crop_sha for f in rows}
    assert len(crop_shas) < len(rows)                       # crops deduped to distinct faces
    assert all(f.crop_sha is not None for f in rows)        # every face points at a rep crop
    assert all(f.embedding is not None for f in rows)       # all embeddings preserved
```
For a looped single-face fixture clip (the `face_clip` fixture loops one face), the within-video group count is 1, so `len(crop_shas) == 1` while `len(rows) > 1` — the strongest form of the dedup assertion. If the existing test uses such a clip, assert `len(crop_shas) == 1` explicitly.

- [ ] **Step 4: Run detection + clustering tests**

Run: `cd backend && .venv/bin/python -m pytest -q tests/test_faces_handlers.py tests/test_pipeline_integration.py tests/test_faces_recluster_handler.py tests/test_faces_hero.py`
Expected: PASS — faces still stored with embeddings + clustering/hero still resolve (crops are shared but valid). The new assertion confirms crops < faces.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/handlers.py backend/tests/test_faces_handlers.py
git commit -m "feat(faces): store one crop per distinct face per video (dedupe detection crops)"
```

---

## Task 3: Full suite green

- [ ] **Step 1: Run the whole backend suite**

Run: `cd backend && .venv/bin/python -m pytest tests/ -W ignore >/dev/null 2>&1; echo rc=$?`
Expected: `rc=0` (4 Postgres-gated tests skip without `FRAMEWISE_TEST_DATABASE_URL`; that's fine — this change is dialect-agnostic). If a contract/schemathesis test flakes (huge-int `/api/videos`), re-run it once to confirm it's the known pre-existing flake, not this change.

- [ ] **Step 2: Commit (only if a fix was needed)** — otherwise skip.

---

## Notes for the implementer

- Hold-in-memory is intentional and bounded (a video's detections: embedding ~2 KB + aligned crop ~37 KB each). Do NOT stream-save crops per chunk anymore — that's the behavior being removed.
- `min_cluster_size=1` is deliberate: every detection (even a person seen once) must get a group + a crop. Do not use the people-clustering `min_cluster_size` here.
- Keep ALL Face rows (one per detection, all embeddings) — only the crop *images* are deduped. Global `recluster`/`assign_online` read embeddings, so accuracy is unchanged.
- `r.bbox` is a numpy array; serialize as `json.dumps([float(x) for x in d["bbox"]])` exactly as before.
- Do not touch detection-frame storage, `recluster`, `assign_online`, or the people model.
