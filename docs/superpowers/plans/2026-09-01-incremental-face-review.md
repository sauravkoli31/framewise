# Incremental Face Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make qualifying face groups reviewable immediately after each video's detection commit while the remaining source videos continue processing.

**Architecture:** Complete each video depth-first by correcting queue priorities, then create provisional unreviewed clusters inside `DETECT_FACES` after existing-person assignment. Reuse the gated progress SSE feed to refresh lightweight identity queries globally and refresh the full Review queue only when its landing grid is visible.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, PostgreSQL/pgvector, pytest, React 19, TypeScript 6, TanStack Query 5, Vitest, Testing Library, MSW.

**Spec:** `docs/superpowers/specs/2026-09-01-incremental-face-review-design.md`

## Global Constraints

- People must continue listing only identities accepted by `confirmed_person_ids_subq()`.
- A review group requires at least `HDBSCAN_MIN_CLUSTER_SIZE` quality-passing detections; singletons and rejected faces remain unassigned.
- Face rows, provisional person/cluster rows, video readiness, and the coalesced maintenance enqueue commit atomically.
- An already-`READY` detection replay is a no-op; a rescan remains valid because sampling resets the video to `DETECTING`.
- Source filesystem discovery remains atomic.
- Expanded Review state must not be reordered by incoming groups.
- No new worker role, queue type, API endpoint, or database migration.

---

### Task 1: Immediate provisional clusters

**Files:**
- Modify: `backend/framewise/faces/cluster.py`
- Modify: `backend/framewise/faces/handlers.py`
- Test: `backend/tests/test_faces_cluster_online.py`
- Test: `backend/tests/test_faces_handlers.py`

**Interfaces:**
- Produces: `cluster_video_unassigned(session: Session, video_id: int, group_labels: dict[int, int], min_cluster_size: int = cfg.HDBSCAN_MIN_CLUSTER_SIZE) -> int`.
- Consumes: `assign_online`, `Face`, `FaceCluster`, `Person`, `ClusterStatus`, embedding normalization helpers, and the within-video labels already computed by `detect_faces`.

- [ ] **Step 1: Write failing unit tests for provisional creation and filtering**

Add these focused helpers and tests to `test_faces_cluster_online.py`:

```python
def _video_and_frame(s):
    src = Source(label="incremental", root_path="/media")
    s.add(src)
    s.flush()
    video = Video(
        source_id=src.id,
        abs_path="/media/clip.mp4",
        content_hash="incremental",
        filename="clip.mp4",
    )
    s.add(video)
    s.flush()
    frame = DetectionFrame(video_id=video.id, ts_seconds=1, image_sha="a" * 64)
    s.add(frame)
    s.flush()
    return video, frame


def _near_axis(axis: int, jitter: float = 0.0):
    vector = np.zeros(512, dtype=np.float32)
    vector[axis] = 1.0
    vector[(axis + 1) % 512] = jitter
    return l2_normalize(vector)


def test_cluster_video_unassigned_creates_review_group(tmp_path):
    eng, Session = _setup(tmp_path)
    with Session() as s:
        video, frame = _video_and_frame(s)
        a = _add_face(s, video.id, frame.id, 0, _near_axis(0))
        b = _add_face(s, video.id, frame.id, 1, _near_axis(0, 0.01))
        created = cluster_video_unassigned(s, video.id, {a.id: 7, b.id: 7})
        s.commit()
        cluster = s.scalar(select(FaceCluster))
        assert created == 1
        assert cluster.status == ClusterStatus.UNREVIEWED.value
        assert {s.get(Face, a.id).cluster_id, s.get(Face, b.id).cluster_id} == {cluster.id}
        assert s.get(Person, cluster.person_id).cover_face_id in {a.id, b.id}


def test_cluster_video_unassigned_leaves_singletons_and_bad_faces_unassigned(tmp_path):
    eng, Session = _setup(tmp_path)
    with Session() as s:
        video, frame = _video_and_frame(s)
        singleton = _add_face(s, video.id, frame.id, 0, _near_axis(0))
        rejected = _add_face(s, video.id, frame.id, 1, _near_axis(0), flags=1)
        assert cluster_video_unassigned(
            s, video.id, {singleton.id: 1, rejected.id: 1}
        ) == 0
        assert singleton.person_id is None
        assert rejected.person_id is None
```

- [ ] **Step 2: Run the new unit tests and verify RED**

Run:

```bash
cd backend
FRAMEWISE_TEST_DATABASE_URL="$FRAMEWISE_TEST_DATABASE_URL" .venv/bin/python -m pytest -q \
  tests/test_faces_cluster_online.py -k cluster_video_unassigned
```

Expected: collection/import failure because `cluster_video_unassigned` does not exist.

- [ ] **Step 3: Implement `cluster_video_unassigned` minimally**

In `cluster.py`, query only face ids supplied in `group_labels` and require:

```python
Face.video_id == video_id
Face.person_id.is_(None)
Face.embedding.is_not(None)
Face.quality_flags == 0
Face.ignored == False
```

Group faces by `group_labels[face.id]`; for each group meeting the threshold, compute a normalized mean centroid, choose the medoid with `np.argmax(rows @ centroid)`, create a provisional `Person` and version-1 `UNREVIEWED` `FaceCluster`, set the cover face, and assign every member's `person_id` and `cluster_id`. Return the number of clusters created.

- [ ] **Step 4: Run the focused unit tests and verify GREEN**

Run the command from Step 2. Expected: both new tests pass.

- [ ] **Step 5: Write failing handler tests for immediate API-visible rows and replay safety**

Extend the existing long face-clip pipeline test:

```python
def test_detect_faces_creates_review_group_before_recluster(tmp_path, monkeypatch):
    # Arrange a long one-face clip and drive jobs only through DETECT_FACES.
    # Assert RECLUSTER is still queued.
    with Session() as s:
        cluster = s.scalar(select(FaceCluster))
        assert cluster is not None
        assert cluster.status == ClusterStatus.UNREVIEWED.value
        assert s.scalar(select(Person).where(Person.id == cluster.person_id)) is not None
```

Update the replay test to record person/cluster ids before enqueueing a second `DETECT_FACES`, then assert the ids and row counts are unchanged afterward.

- [ ] **Step 6: Run the handler tests and verify RED**

Run:

```bash
cd backend
.venv/bin/python -m pytest -q tests/test_faces_handlers.py \
  -k 'creates_review_group_before_recluster or idempotent_on_rerun'
```

Expected: no cluster exists before the maintenance recluster, and replay changes persisted rows.

- [ ] **Step 7: Wire provisional creation and the ready replay guard into `detect_faces`**

At handler entry, return immediately when `v.status == VideoStatus.READY.value`. While inserting faces, retain each inserted `Face` object with its original local label. Flush once, call `assign_online`, then call:

```python
cluster_video_unassigned(
    s,
    v.id,
    {face.id: group_label for face, group_label in inserted_faces},
)
```

Keep `v.status = READY` and `enqueue_coalesced(RECLUSTER, priority=50)` in the same transaction.

- [ ] **Step 8: Run backend face tests and commit**

Run:

```bash
cd backend
.venv/bin/python -m pytest -q tests/test_faces_cluster_online.py tests/test_faces_handlers.py
```

Expected: pass. Commit `feat(faces): create review groups per video`.

---

### Task 2: Depth-first pipeline priorities

**Files:**
- Modify: `backend/framewise/media/handlers.py`
- Test: `backend/tests/test_scan_enqueue_dedupe.py`
- Test: `backend/tests/test_faces_handlers.py`

**Interfaces:**
- Produces: priority ordering `DETECT_FACES=10`, `SAMPLE_FRAMES=20`, `THUMBNAIL=30`, `PROBE=40`, `RECLUSTER=50`, `HASH_VIDEO=200`.
- Consumes: the existing ascending `(priority, id)` claim order in `jobs.queue.claim_next`.

- [ ] **Step 1: Write failing priority regression tests**

After running only `SCAN_SOURCE`, assert each queued probe has priority 40. Add a queue-order test with one pending probe plus the downstream job created for the first video:

```python
with Session() as s:
    q.enqueue(s, JobType.PROBE, {"video_id": 2}, priority=40)
    q.enqueue(s, JobType.THUMBNAIL, {"video_id": 1}, priority=30)
    s.commit()
with eng.connect() as conn:
    claimed = q.claim_next(conn, "w", 60)
assert claimed["type"] == JobType.THUMBNAIL.value
assert claimed["payload"]["video_id"] == 1
```

In the handler integration test, assert the first video reaches `READY` while a second video's `PROBE` remains queued.

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```bash
cd backend
.venv/bin/python -m pytest -q tests/test_scan_enqueue_dedupe.py tests/test_faces_handlers.py \
  -k 'priority or first_video'
```

Expected: scan-generated probes use priority 10 and the first video does not complete before the probe backlog.

- [ ] **Step 3: Correct the handler priorities and comments**

Change `SCAN_SOURCE`'s per-video enqueue to `PROBE` priority 40. Change `THUMBNAIL` to enqueue `SAMPLE_FRAMES` at 20. Keep `DETECT_FACES` at 10 and `RECLUSTER` at 50. Update comments to state that lower numeric values are claimed first and downstream stages preempt upstream backlog.

- [ ] **Step 4: Run focused and queue suites, then commit**

Run:

```bash
cd backend
.venv/bin/python -m pytest -q tests/test_scan_enqueue_dedupe.py tests/test_queue.py tests/test_faces_handlers.py
```

Expected: pass. Commit `fix(pipeline): process videos depth first`.

---

### Task 3: Shared live identity signal and People banner

**Files:**
- Create: `frontend/src/state/LiveIdentityContext.tsx`
- Create: `frontend/src/components/ReadyToReviewBanner.tsx`
- Modify: `frontend/src/hooks/queries/progress.ts`
- Modify: `frontend/src/app/Shell.tsx`
- Modify: `frontend/src/app/People.tsx`
- Test: `frontend/src/state/__tests__/LiveIdentityContext.test.tsx`
- Test: `frontend/src/app/__tests__/People.test.tsx`

**Interfaces:**
- Produces: `LiveIdentityProvider`, `useLiveIdentity(): { active: boolean; detectedRevision: number }`, and `ReadyToReviewBanner`.
- Consumes: `useProgressStream`, `reviewKeys.summary`, `peopleKeys.list`, and `identityKeys.attention`.

- [ ] **Step 1: Write failing provider tests**

Mock `useProgressStream` across rerenders. Verify an increase from `detected=1` to `detected=2` invalidates only lightweight identity keys and increments `detectedRevision`; an unchanged frame does neither. Verify `active` follows the progress hook.

```tsx
expect(invalidateQueries).toHaveBeenCalledWith({ queryKey: reviewKeys.summary });
expect(invalidateQueries).toHaveBeenCalledWith({ queryKey: peopleKeys.list });
expect(invalidateQueries).toHaveBeenCalledWith({ queryKey: identityKeys.attention });
expect(result.current.detectedRevision).toBe(1);
```

- [ ] **Step 2: Run the provider test and verify RED**

Run:

```bash
cd frontend
pnpm exec vitest run src/state/__tests__/LiveIdentityContext.test.tsx
```

Expected: module not found.

- [ ] **Step 3: Expose `active` from progress and implement the provider**

Return `active` from `useProgressStream`. The provider keeps the previous
`totals.detected` in a ref, ignores the initial snapshot, and on an increase:

```tsx
void qc.invalidateQueries({ queryKey: reviewKeys.summary });
void qc.invalidateQueries({ queryKey: peopleKeys.list });
void qc.invalidateQueries({ queryKey: identityKeys.attention });
setDetectedRevision((value) => value + 1);
```

Mount `LiveIdentityProvider` once around the Shell tree so the Review badge and routed pages share the signal.

- [ ] **Step 4: Write failing People banner tests**

Add MSW responses for an empty confirmed People list and a Review summary total of 3. Assert `3 face groups ready to review`, a `/review` link, and active copy when the context reports processing. Assert the banner renders in the empty People state.

- [ ] **Step 5: Implement `ReadyToReviewBanner` and mount it in both People branches**

The component uses `useReviewSummary()` and `useLiveIdentity()`, returns null for total zero, and renders singular/plural count plus conditional `More may appear while videos are processing.` copy.

- [ ] **Step 6: Run focused frontend tests and commit**

Run:

```bash
cd frontend
pnpm exec vitest run src/state/__tests__/LiveIdentityContext.test.tsx src/app/__tests__/People.test.tsx src/app/__tests__/Shell.test.tsx
```

Expected: pass. Commit `feat(people): show live review backlog`.

---

### Task 4: Live Review refresh without active-review disruption

**Files:**
- Modify: `frontend/src/app/Review.tsx`
- Test: `frontend/src/app/__tests__/Review.test.tsx`

**Interfaces:**
- Consumes: `useLiveIdentity().detectedRevision`, `useLiveIdentity().active`, and each existing `useReviewQueue().refetch` function.
- Produces: landing-grid live refresh, deferred expanded refresh, and processing-aware empty copy.

- [ ] **Step 1: Write failing Review tests**

Add tests that rerender with a higher `detectedRevision` and assert:

```tsx
expect(reviewRequestCount).toBeGreaterThan(initialRequestCount);
```

while the landing grid is open. Open a cluster, increment the revision, and assert no queue request occurs until Back returns to the landing grid. Add an empty-queue test that expects processing copy while `active=true` and settled copy while `active=false`.

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```bash
cd frontend
pnpm exec vitest run src/app/__tests__/Review.test.tsx -t 'live|processing'
```

Expected: no query refetch and no processing-aware copy.

- [ ] **Step 3: Implement revision-driven refresh**

Track the last observed revision and a `pendingLiveRefresh` flag. On revision increase:

- if landing: refetch the enabled general queues or the enabled person queue;
- if expanded: set `pendingLiveRefresh=true` only.

When `expanded` transitions false with a pending refresh, clear the flag and refetch. Do not mutate `pointer`, `items`, or the current cluster during the expanded state.

- [ ] **Step 4: Implement processing-aware empty state**

Use `active` to select the empty hint:

```tsx
hint={active
  ? "Videos are still processing. New face groups will appear automatically."
  : "No face groups left to review."}
```

- [ ] **Step 5: Run the Review suite and commit**

Run:

```bash
cd frontend
pnpm exec vitest run src/app/__tests__/Review.test.tsx
```

Expected: pass. Commit `feat(review): refresh groups during processing`.

---

### Task 5: Full verification

**Files:**
- Verify all files changed in Tasks 1-4.

**Interfaces:**
- Consumes: the complete implementation.
- Produces: evidence that backend, frontend, formatting, types, build, and schema contract remain valid.

- [ ] **Step 1: Run the full backend suite**

Run from `backend/` with the dedicated PostgreSQL test URL:

```bash
.venv/bin/python -m pytest -q
```

Expected: 100% pass; the suite includes OpenAPI drift verification.

- [ ] **Step 2: Run the complete frontend suite**

```bash
cd frontend
pnpm exec vitest run
```

Expected: all test files and tests pass.

- [ ] **Step 3: Run static and production checks**

```bash
cd frontend
pnpm lint
pnpm build
cd ..
git diff --check
```

Expected: exit 0. Existing lint and chunk-size warnings may remain, but no new errors.

- [ ] **Step 4: Review repository state and final diff**

```bash
git status --short
git diff --stat origin/master...HEAD
git diff origin/master...HEAD
```

Confirm the diff implements every acceptance criterion and contains no unrelated changes.
