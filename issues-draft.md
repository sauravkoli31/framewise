# GitHub Issues — Dry Run Draft

**39 issues** rendered from `analysis-report.md`, each conforming exactly to the locked template. Deduplicated (one issue per distinct finding). No issue below Medium unless flagged a quick win. **Nothing has been created on GitHub yet — awaiting approval.**

Locked template (all issues conform):

```
## Summary / ## Location / ## Category / ## Severity / ## Description / ## Evidence / ## Recommended Fix / ## Effort / ## Labels
```

Pre-created labels: `category:{performance,security,code-smell,correctness,architecture,data}`, `severity:{critical,high,medium,low}`, `persona:{cybersecurity-engineer,senior-software-engineer,solutions-architect,data-engineer,performance-engineer}`.

---

## F01 — Rescan/RECLUSTER stalls: `auto_merge` deletes a Person still referenced by `person_references` (FK violation)

## Summary
An auto-merge can delete a Person that still has a `person_references` row, raising an FK error that rolls back and permanently stalls every future RECLUSTER.

## Location
`backend/framewise/faces/merge.py:80` (related: `backend/framewise/db/models.py:92`, `backend/framewise/faces/handlers.py:108`)

## Category
Correctness

## Severity
Critical

## Description
`_apply_merge` reassigns a losing person's `Face`/`FaceCluster` rows to the survivor but never touches `person_references.person_id`, which has no `ondelete` clause. `attach_reference` allows attaching a reference to a person with no confirmed clusters, so that person can still be chosen as the losing side of a complete-linkage auto-merge. `session.delete(p)` then raises `IntegrityError` under `PRAGMA foreign_keys=ON` (SQLite) / RESTRICT (Postgres), rolling back the whole recluster transaction. Because the same faces produce the same merge decision on every retry, this deterministically fails every future coalesced RECLUSTER — which is the only thing that flips `Video.status` from `CLUSTERING` to `READY`, permanently stalling all video processing until manual intervention.

## Evidence
```python
_log(session, "auto_merge", snap)
for p in gone_persons:
    if p is not None:
        session.delete(p)
session.flush()
```

## Recommended Fix
Before deleting `gone_persons`, reassign or null `person_references.person_id` for any reference rows pointing at a gone person (e.g. `session.execute(update(PersonReference).where(PersonReference.person_id.in_(gone_pids)).values(person_id=survivor_pid))`), mirroring the ordering discipline already used in `review.py`'s `undo()`.

## Effort
S

## Labels
category:correctness, severity:critical, persona:data-engineer

---

## F02 — Rescanning a processed video crashes on `DetectionFrame` FK violation and marks it FAILED

## Summary
Re-sampling a previously-processed video deletes `DetectionFrame` rows while existing `Face` rows still reference them, causing an FK crash that marks the video FAILED on every rescan.

## Location
`backend/framewise/media/handlers.py:382` (related: `backend/framewise/faces/handlers.py:42`, `backend/framewise/db/session.py`)

## Category
Correctness

## Severity
Critical

## Description
`sample_frames_video` deletes a video's `DetectionFrame` rows before re-sampling, but if the video was previously fully processed its `Face` rows still reference the old `DetectionFrame` ids via `frame_id` (no `ondelete`, and `PRAGMA foreign_keys=ON` is set for every SQLite connection). Stale `Face` cleanup only happens later inside `DETECT_FACES`, which runs after `SAMPLE_FRAMES`. So on an mtime-triggered rescan of a previously-`READY` video (`upsert_video` sets `status=PENDING` and re-enqueues PROBE→THUMBNAIL→SAMPLE_FRAMES), this delete always fails with `IntegrityError`, is rolled back by `_video_txn`, and the video is marked FAILED with stale face/person data left in place.

## Evidence
```python
s.execute(delete(PreviewFrame).where(PreviewFrame.video_id == v.id))
s.execute(delete(DetectionFrame).where(DetectionFrame.video_id == v.id))
```

## Recommended Fix
Delete this video's `Face` rows (or at least those pointing at the frames being replaced) in `sample_frames_video` before deleting `DetectionFrame`, mirroring the delete-before-insert idempotency already used in `detect_faces`; alternatively add `ondelete='CASCADE'` on `faces.frame_id`.

## Effort
S

## Labels
category:correctness, severity:critical, persona:data-engineer

---

## F03 — `recluster_job` holds one SQLite write lock across clustering + merge + hero I/O → "database is locked"

## Summary
`recluster_job` runs clustering, person merge, and hero image disk I/O inside a single uncommitted transaction, holding SQLite's write lock long enough to fail concurrent writers.

## Location
`backend/framewise/faces/handlers.py:108`

## Category
Data

## Severity
High

## Description
`recluster_job` runs `recluster()`, `auto_merge_persons()`, and `compute_cluster_heroes()` (per-candidate `cv2.imread`/`imencode` disk I/O) inside a single `Session` with only one `s.commit()` at the very end. On SQLite (the default backend), the first write inside `recluster()` takes the reserved write lock and holds it until the final commit. Any other job in the pool needing to write during that window (DETECT_FACES, EMBED_REFERENCE, PROBE) blocks for `busy_timeout=5000ms` and then fails with "database is locked" — easy to exceed given O(N²) clustering plus hero image I/O on a large backlog.

## Evidence
```python
with Session(bind=ctx["conn"]) as s:
    if s.bind.dialect.name == "postgresql":
        s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": RECLUSTER_LOCK_KEY})
    recluster(s)
    from framewise.faces.merge import auto_merge_persons
    auto_merge_persons(s)
    compute_cluster_heroes(s)
    ...
    s.commit()
```

## Recommended Fix
Commit after `recluster()`'s writes and again after `auto_merge_persons()`, and/or batch `compute_cluster_heroes()` into periodically-committed slices (as `purge_source_derived` already does) so the SQLite write lock is not held for the whole pipeline.

## Effort
M

## Labels
category:data, severity:high, persona:data-engineer

---

## F04 — recluster cluster-assembly loop is O(K·N) (double full scan per cluster)

## Summary
After labeling, `recluster` rebuilds each cluster's member and row-index lists with two full comprehensions over all ids/labels, giving O(K·N) work that is avoidable in a single pass.

## Location
`backend/framewise/faces/cluster.py:140`

## Category
Performance

## Severity
High

## Description
For each kept label, `recluster` loops over every label and rebuilds the member list and row-index list with two full comprehensions over `ids`/`labels`. This is O(K·N) where K = number of final clusters and N = number of unassigned faces. With tens of thousands of noise/unassigned faces and thousands of clusters this is ~10⁹ Python iterations, entirely avoidable — the grouping can be done in a single O(N) pass. This is the highest-leverage quick win against the known recluster bottleneck.

## Evidence
```python
for label in sorted(set(labels) - {-1}):
    members = [i for i, lb in zip(ids, labels) if int(lb) == label]
    rows = mat[[k for k, lb in enumerate(labels) if int(lb) == label]]
```

## Recommended Fix
Do one pass building `label -> list-of-row-indices` (a `defaultdict`), then iterate the dict; slice `mat` once per label with the collected indices.

## Effort
S

## Labels
category:performance, severity:high, persona:performance-engineer

---

## F05 — No React error boundary — any render exception blanks the whole app

## Summary
The app mounts with no error boundary anywhere, so a single uncaught render exception unmounts the entire React tree to a blank screen.

## Location
`frontend/src/main.tsx:12` (related: `frontend/src/app/routes.tsx`)

## Category
Correctness

## Severity
High

## Description
The whole app is mounted with only `ThemeProvider`/`QueryClientProvider`/`RouterProvider` — no `ErrorBoundary`, `componentDidCatch`, or router `errorElement` exists in the codebase. Any uncaught render-time exception in a leaf component (e.g. a null-deref on an unexpected API shape in `People.tsx` or `Review.tsx`) unmounts the entire React tree to a blank white screen instead of degrading a single panel.

## Evidence
```tsx
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </ThemeProvider>
  </React.StrictMode>,
);
```

## Recommended Fix
Add a top-level `ErrorBoundary` component around `RouterProvider` (or per-route `errorElement` in `routes.tsx`) that renders a fallback UI instead of a blank page.

## Effort
S

## Labels
category:correctness, severity:high, persona:senior-software-engineer

---

## F06 — RECLUSTER and MATCH_REFERENCE never renew their job lease → reclaim can double-process them

## Summary
Long-running RECLUSTER and MATCH_REFERENCE jobs never heartbeat their lease, so the orphan reclaimer can requeue them mid-execution and a second worker can run them concurrently.

## Location
`backend/framewise/faces/reference_search_handler.py:27` (related: `backend/framewise/faces/handlers.py:108`, `backend/framewise/worker/loop.py`)

## Category
Correctness

## Severity
High

## Description
`queue.renew_lease` is only ever called from `media/handlers.py`'s scan heartbeat; `recluster_job` and `match_reference` have no equivalent despite both doing long, unbounded full-library work. If either exceeds `FRAMEWISE_JOB_LEASE_SECONDS` (default 1200s), `worker.loop`'s periodic `reclaim_orphans` (60s cadence) requeues it while still executing, and a second worker process (multi-worker is supported on SQLite too) claims and re-runs it concurrently. `match_reference`'s intermediate `write()` calls update `reference_searches` by id only — not fenced by lease_epoch/worker_id — so two concurrent runs interleave conflicting scanned/status/result writes on the same row.

## Evidence
```python
def write(**vals):
    with Session(bind=engine) as s:
        s.execute(update(ReferenceSearch).where(ReferenceSearch.id == sid).values(**vals))
        s.commit()
...
    while True:
        with Session(bind=engine) as s:
            rows = s.execute(...).all()
        ...
        write(scanned=scanned)
```

## Recommended Fix
Call `queue.renew_lease(ctx['conn'], ctx['job_id'])` periodically inside both `recluster_job`'s and `match_reference`'s long loops, matching the heartbeat pattern already used by the scan body.

## Effort
M

## Labels
category:correctness, severity:high, persona:data-engineer

---

## F07 — `review_list` N+1 (per-cluster count + per-medoid get) amplified by whole-backlog auto-paging

## Summary
Each cluster on a review page triggers a separate count query plus per-medoid `s.get` lookups, and the frontend auto-pages the entire backlog, producing thousands of round-trips before the grid renders.

## Location
`backend/framewise/api/routers/faces.py:128` (related: `frontend/src/hooks/queries/review.ts:59`)

## Category
Performance

## Severity
High

## Description
For each cluster on the page, `review_list` runs a separate `SELECT COUNT(DISTINCT video_id)` and calls `_sample_crops`, which issues up to 4 `s.get(Face, fid)` per-row lookups plus a fallback SELECT per cluster (~50–300 queries per 50-cluster page). The frontend `useReviewQueue` auto-pages the entire backlog to exhaustion, so a 3000-cluster review landing fires ~60 pages × this N+1 = thousands of round-trips before the grid renders.

## Evidence
```python
vids = s.scalar(select(func.count(func.distinct(Face.video_id)))
                .where(Face.cluster_id == c.id)) or 0
items.append({... "sample_crops": _sample_crops(s, c), ...})
```

## Recommended Fix
Batch the distinct-video counts for all page cluster_ids in one `GROUP BY` query, and batch-fetch all sample-crop faces for the page in one `Face.id.in_(...)` query instead of per-cluster/per-medoid lookups. (Pairs with F29's on-demand paging.)

## Effort
M

## Labels
category:performance, severity:high, persona:performance-engineer

---

## F08 — `person_representatives` reloads all embeddings + refits KMeans per person on every `detect_faces` job

## Summary
`person_representatives` loads every assigned face embedding and refits per-person KMeans with no caching, and runs once per video during import (and again per recluster), becoming quadratically slower as the library grows.

## Location
`backend/framewise/faces/cluster.py:55` (related: `backend/framewise/faces/medoids.py`, `backend/framewise/faces/merge.py:89`)

## Category
Performance

## Severity
High

## Description
`assign_online()` calls `person_representatives(session)` with no person filter, which loads and unpacks EVERY assigned quality-passing face in the DB, then runs `KMeans(n_init=10)` per person. This runs once per video inside `detect_faces` (handlers.py:99) and again per recluster via `auto_merge_persons`, with zero caching. Cost scales as O(videos × total_assigned_faces + videos × persons × KMeans); with thousands of videos and thousands of provisional persons it becomes the dominant repeated import cost and gets quadratically slower as the library grows.

## Evidence
```python
reps = person_representatives(session)
if not reps:
    return 0
pids = list(reps.keys())
blocks = [reps[p] for p in pids]
rep_mat = np.concatenate(blocks, axis=0)                 # (sum_k, DIM)
```

## Recommended Fix
Cache the per-person representative matrix (persist reps or memoize keyed on a per-person faces version) and invalidate only for persons whose faces changed, instead of reloading every embedding and refitting KMeans for all persons on every video.

## Effort
M

## Labels
category:performance, severity:high, persona:performance-engineer

---

## F09 — `greedy_threshold_labels` is a pure-Python O(N·K·DIM) loop recomputing the centroid norm each comparison

## Summary
The cross-video clustering stage runs a pure-Python double loop that recomputes each group's L2 norm on every comparison, the core O(N²) recluster cost.

## Location
`backend/framewise/faces/core.py:30`

## Category
Performance

## Severity
High

## Description
`greedy_threshold_labels` (two_stage_labels stage 2) runs over per-video unit centroids. For each row it Python-loops over every existing group computing `vec @ centroid` AND `np.linalg.norm(centroid)` — the norm is recomputed on every comparison even though a centroid only changes when a member is appended. This is the known O(N²) recluster lever: N = number of per-video identity units (tens of thousands at scale), K = groups formed. At 30k units it is tens of millions of numpy dot/norm calls with Python overhead — seconds to minutes per recluster.

## Evidence
```python
for g in range(len(sums)):
    centroid = sums[g]
    sim = float(vec @ centroid) / (float(np.linalg.norm(centroid)) or 1.0)
    if sim >= best_sim:
        best, best_sim = g, sim
```

## Recommended Fix
Cache each group's norm and update it incrementally on append; batch the per-row comparison as a single matmul of `vec` against a stacked `(K, DIM)` centroid matrix instead of a Python loop over groups.

## Effort
M

## Labels
category:performance, severity:high, persona:performance-engineer

---

## F10 — Documented `FRAMEWISE_PASSWORD_HASH` auth is never implemented — the app has no authentication

## Summary
The documented password gate is a silent no-op: `password_hash` is declared and advertised but never read or enforced anywhere, leaving all endpoints open.

## Location
`backend/framewise/config.py:17` (related: `backend/.env.example`)

## Category
Security

## Severity
High

## Description
`config.py` declares `password_hash` and `.env.example` advertises it as "gate the app behind a password ... Unset = no auth", but no code anywhere reads or enforces `password_hash` (grep confirms it appears only at its definition). A user who follows the docs and sets `FRAMEWISE_PASSWORD_HASH` gets a silent no-op and a false sense of protection: every endpoint, including destructive ones (`DELETE /api/sources/{id}`, rebuild) and biometric reads (`/api/artifacts/*`, video stream), remains fully open. This breaks badly the moment the port is reachable beyond loopback.

## Evidence
```python
password_hash: str | None = None

# backend/.env.example:
# Optional: gate the app behind a password. Store only the hash, never the
# plaintext. Unset = no auth.
# FRAMEWISE_PASSWORD_HASH=
```

## Recommended Fix
Either implement the password gate (a middleware/dependency requiring a valid credential on all `/api/*` routes when `password_hash` is set) or remove the setting and its docs so operators aren't misled into thinking the app is protected.

## Effort
M

## Labels
category:security, severity:high, persona:cybersecurity-engineer

---

## F11 — `HostOriginGuard` is spoofable and passes absent-Origin mutations — no real auth once bound beyond loopback

## Summary
The only access control on mutating endpoints is a Host/Origin guard that a non-browser client trivially bypasses, giving a misleading impression of protection.

## Location
`backend/framewise/api/security.py:18` (related: `Makefile` `API_HOST` override)

## Category
Security

## Severity
High

## Description
`HostOriginGuard`'s Host allowlist `{127.0.0.1, localhost}` only defends browser DNS-rebinding; a direct network client sets `Host: localhost` freely, and the Origin check is skipped entirely when Origin is absent (curl/scripts send no Origin). The Makefile documents `make api API_HOST=0.0.0.0` as a supported override, so binding to the LAN plus this bypass lets any host curl every mutating route (e.g. `DELETE /api/sources/{id}`) with zero authentication.

## Evidence
```python
host = (request.headers.get("host") or "").split(":")[0]
if host and host not in ALLOWED_HOSTS:
    return JSONResponse(...bad_host..., status_code=400)
if request.method in MUTATING:
    origin = request.headers.get("origin")
    if origin and origin not in self.allowed_origins:
        return JSONResponse(...bad_origin..., status_code=403)
```

## Recommended Fix
Treat the Host allowlist as anti-DNS-rebinding only, not authentication; add a real auth check (see F10) for mutating/sensitive routes. Consider rejecting mutations that carry neither a valid Origin nor an authenticated credential rather than allowing absent-Origin by default.

## Effort
M

## Labels
category:security, severity:high, persona:cybersecurity-engineer

---

## F12 — ml-config endpoints are unauthenticated — inference repoint (frame exfiltration) + SSRF + token exfiltration

## Summary
Unauthenticated ml-config PUT and `/test` endpoints let any caller repoint face inference to an attacker host (exfiltrating users' private video frames), use the backend as an SSRF proxy, and exfiltrate the stored ML bearer token.

## Location
`backend/framewise/api/routers/ml_config.py:39` and `backend/framewise/api/routers/ml_config.py:69` (related: `backend/framewise/faces/inference.py`)

## Category
Security

## Severity
High

## Description
`PUT /ml-config` lets any caller set `ml.mode=remote` plus an arbitrary `remote_uri`/`remote_token` with no authentication; once repointed, the worker JPEG-encodes and POSTs decoded frames of the user's private videos to that URL. Separately, `POST /ml-config/test` fetches an attacker-supplied `remote_uri`: it GETs `{base}/healthz`, then GETs `{base}/v1/hardware` with the stored ML bearer token in the Authorization header, and reflects the response body back — so an attacker can (a) exfiltrate the configured ML token by pointing at their own server, and (b) use the backend as an SSRF proxy to probe internal services / cloud metadata (169.254.169.254) with the response reflected. Both stem from the same router lacking auth and remote_uri validation.

## Evidence
```python
# PUT /ml-config
if remote_token is not None:
    updates["ml.remote_token"] = remote_token

# POST /ml-config/test
base = remote_uri.rstrip("/")
headers = {"Authorization": f"Bearer {token}"}
    h = client.get(f"{base}/healthz");  h.raise_for_status()
    hw = client.get(f"{base}/v1/hardware", headers=headers); hw.raise_for_status()
return ok({"ok": True, "hardware": hw.json(), "error": None})
```

## Recommended Fix
Gate all ml-config mutations and `/test` behind authentication; validate `remote_uri` against an allowlist / scheme+host restrictions and block private/link-local/metadata IP ranges before fetching; do not send the stored token to a caller-supplied host and do not reflect the raw response body.

## Effort
M

## Labels
category:security, severity:high, persona:cybersecurity-engineer

---

## F13 — `ClusterStatus` enum exists but every call site uses raw string literals

## Summary
A `ClusterStatus` enum is defined but never used; ~10 call sites read/write the untyped `status` column with bare strings, so any typo silently corrupts the review queue with no type or test to catch it.

## Location
`backend/framewise/faces/review.py:98` (related: `backend/framewise/contracts/enums.py`, `backend/framewise/api/routers/faces.py`, `backend/framewise/faces/merge.py`)

## Category
Code Smell

## Severity
High

## Description
`contracts/enums.py` defines `ClusterStatus` (UNREVIEWED/NAMED/IGNORED/NEEDS_REVIEW) but it is referenced nowhere outside its own definition/test. `review.py`, `cluster.py`, `merge.py`, `hero.py`, `reference_candidates.py`, and `api/routers/faces.py` all read/write `FaceCluster.status` via bare strings. Since the DB column is untyped text, a typo in any of these sites (e.g. `"Named"` or `"unreveiwed"`) would silently fail to match and no test or type-checker would catch it — clusters would vanish from or never leave the review queue.

## Evidence
```python
c.status = "named"
...
c.status = "ignored"
...
# api/routers/faces.py
select(FaceCluster).where(FaceCluster.status == "unreviewed")
# faces/merge.py
.where(FaceCluster.status == "named", FaceCluster.person_id.is_not(None))
```

## Recommended Fix
Route all cluster-status reads/writes through the existing `ClusterStatus` enum (e.g. `c.status = ClusterStatus.NAMED.value`) so a misspelling is a `NameError` at import time instead of a silent runtime mismatch.

## Effort
M

## Labels
category:code-smell, severity:high, persona:senior-software-engineer

---

## F14 — `openapi.json` has drifted (27 documented vs 50 served paths) and nothing enforces the contract

## Summary
The API contract exists in three independently hand-maintained forms (runtime schema, committed `openapi.json`, frontend types) with no cross-checking; the committed schema is stale and the contract test only validates the app against itself.

## Location
`backend/tests/test_contract.py:85` (related: `openapi.json`, `frontend/src/lib/api/models.ts`, `scripts/export_openapi.py`)

## Category
Architecture

## Severity
High

## Description
The API contract exists in three hand-maintained forms: the runtime FastAPI schema (50 served paths), the committed `openapi.json` (27 paths, missing whole feature areas — references, searches, ml-config, preview, hardware, library/stats, force-clear, group-faces, untag), and the frontend's hand-written `models.ts`. The one contract test loads the schema from the LIVE app, so it validates the app against itself and never compares the app to the committed `openapi.json` or the frontend types. As the API grows, the documented contract and client types silently diverge from what the server serves.

## Evidence
```python
schema = st_openapi.from_asgi(
    "/openapi.json",
    app,
    headers={"Host": "127.0.0.1"},
    config=_SCHEMA_CONFIG,
)
```

## Recommended Fix
Add a CI/test step that regenerates `openapi.json` from the app and fails on diff, and generate `frontend/src/lib/api/models.ts` from that schema (`openapi-typescript` is already a devDep) instead of hand-maintaining a third copy.

## Effort
M

## Labels
category:architecture, severity:high, persona:solutions-architect

---

## F15 — Decompression-bomb: image pixel/dimension caps enforced only after `cv2.imdecode` allocates the full image

## Summary
Reference-image handling checks pixel/dimension caps only after fully decoding the upload, so a ~15 MiB highly-compressible image can decode to multiple GB and OOM-kill the worker/ML process.

## Location
`backend/framewise/faces/reference_handler.py:101` (related: `backend/framewise/mlservice/app.py:65`)

## Category
Security

## Severity
Medium

## Description
Both the reference-embed worker and the mlservice call `cv2.imdecode` on up-to-15 MiB input and only then check `MAX_REFERENCE_PIXELS`/`MAX_REFERENCE_SIDE`. The 15 MiB byte cap is not load-bearing for compressible formats: a ~15 MiB lossless PNG (or crafted JPEG) can decode to multiple GB (`height*width*3`), OOM-killing the process before the dimension check runs. This is a single-request memory-exhaustion DoS on the upload path.

## Evidence
```python
img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
...
h, w = int(img.shape[0]), int(img.shape[1])
if w * h > MAX_REFERENCE_PIXELS or max(w, h) > MAX_REFERENCE_SIDE:
    _fail(s, ref, "too_large_pixels")
```

## Recommended Fix
Parse declared dimensions from the image header before decoding (PNG IHDR, JPEG SOF markers) and reject over-cap images pre-decode, or use `PIL.Image` with `MAX_IMAGE_PIXELS` + a draft/verify step so no oversized buffer is ever allocated. Apply to both call sites.

## Effort
M

## Labels
category:security, severity:medium, persona:cybersecurity-engineer

---

## F16 — ML service published on `0.0.0.0:8001` over plaintext HTTP — token and video frames sniffable

## Summary
The shipped ML compose binds `8001` on all host interfaces over plain HTTP, exposing the shared bearer token and decoded video frames to anyone on the network.

## Location
`docker/docker-compose.ml.yml:11`

## Category
Security

## Severity
Medium

## Description
The ML compose publishes `8001:8001`, which Docker binds on all host interfaces, and the service speaks plain HTTP. The shared bearer token and the decoded video frames POSTed to `/v1/process-frames` therefore travel unencrypted and are exposed to anyone on the GPU box's network; `/healthz` is unauthenticated and leaks model/readiness state. The intended SSH-tunnel deployment mitigates this, but the shipped compose exposes it directly with no TLS.

## Evidence
```yaml
    ports:
      - "8001:8001"
    environment:
      FRAMEWISE_ML_REMOTE_TOKEN: "${FRAMEWISE_ML_REMOTE_TOKEN:?set FRAMEWISE_ML_REMOTE_TOKEN}"
```

## Recommended Fix
Bind the published port to a private/loopback interface (e.g. `"127.0.0.1:8001:8001"`) and require the SSH tunnel or a TLS-terminating proxy; document that the token must never traverse an untrusted network in cleartext.

## Effort
S

## Labels
category:security, severity:medium, persona:cybersecurity-engineer

---

## F17 — RECLUSTER is a library-wide singleton, capping clustering at one worker and coupling all video readiness

## Summary
Every DETECT_FACES enqueues a globally-coalesced RECLUSTER whose handler takes a process-wide lock and flips ALL clustering videos to READY, so clustering can never scale past one worker.

## Location
`backend/framewise/faces/handlers.py:118`

## Category
Architecture

## Severity
Medium

## Description
Every DETECT_FACES enqueues a globally-coalesced RECLUSTER (scope=None) whose handler takes a process-wide `pg_advisory_xact_lock`, rebuilds clusters, auto-merges persons, recomputes heroes, then flips ALL videos in CLUSTERING to READY in one UPDATE. Clustering can never run on more than one worker regardless of `FRAMEWISE_WORKER_CONCURRENCY`, and the global CLUSTERING→READY flip couples every video's readiness to whichever recluster happens to run. It is a deliberate single-writer assumption baked into a system that otherwise advertises multi-worker support — the throughput ceiling as the library and worker count grow.

## Evidence
```python
if s.bind.dialect.name == "postgresql":
    s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": RECLUSTER_LOCK_KEY})
recluster(s)
...
s.execute(update(Video).where(Video.status == VS.CLUSTERING.value)
          .values(status=VS.READY.value))
```

## Recommended Fix
Make the READY flip per-video (only the video(s) this run clustered) and treat the global recluster as an explicitly-serialized maintenance job separate from the per-video ingest path, so ingest throughput scales with workers.

## Effort
L

## Labels
category:architecture, severity:medium, persona:solutions-architect

---

## F18 — Remote-ML wire contract is hand-duplicated on both sides instead of living in `contracts/`

## Summary
The mlservice response shape is hand-parsed on the client and hand-built on the server across a network boundary with no shared schema, so any field rename breaks remote inference at runtime with a bare KeyError.

## Location
`backend/framewise/faces/inference.py:84` (related: `backend/framewise/mlservice/app.py` `_face_json`)

## Category
Architecture

## Severity
Medium

## Description
`RemoteBackend.process_frames` hand-parses the mlservice JSON response (`frame["faces"]`, `f["bbox"]`, `f["det_score"]`, `f["landmarks"]`, `f["flags"]`, `f["embedding"]`, `f["aligned_crop"]`) while `mlservice/app.py:_face_json` independently hand-builds those same keys. This is a distributed contract across a process/network boundary with no shared schema — despite a dedicated `contracts/` package existing for exactly this. Renaming or reshaping any field on one side breaks remote inference at runtime with a bare KeyError, and no test pins the two encodings together.

## Evidence
```python
for frame in data:
    faces = []
    for f in frame["faces"]:
        crop = cv2.imdecode(...)
        faces.append(FaceResult(
            bbox=np.asarray(f["bbox"], np.float32),
            det_score=float(f["det_score"]),
            landmarks=np.asarray(f["landmarks"], np.float32),
```

## Recommended Fix
Define the process-frames request/response shape once in `contracts/` (a Pydantic model or TypedDict) and have both `mlservice/app.py` and `RemoteBackend` serialize/deserialize through it.

## Effort
M

## Labels
category:architecture, severity:medium, persona:solutions-architect

---

## F19 — Rebuild's IDLE-only claim makes the declared UNAVAILABLE→REBUILD transition dead — offline sources un-rebuildable

## Summary
The rebuild route hardcodes an IDLE→REBUILD transition instead of the general claim path, so the state machine's declared UNAVAILABLE→REBUILD edge is unreachable and offline-mount sources silently can't be rebuilt.

## Location
`backend/framewise/api/routers/sources.py:335` (related: `backend/framewise/sources/source_ops.py:79`)

## Category
Architecture

## Severity
Medium

## Description
`source_ops._TRANSITIONS` explicitly allows UNAVAILABLE→REBUILD_PURGING (so a wedged-unavailable source isn't permanently un-rebuildable), and scan/delete use `source_ops.claim()` which walks both non-busy states. But the rebuild route bypasses `claim()` and hardcodes `try_transition(IDLE→REBUILD_PURGING)`. For a source parked at UNAVAILABLE (offline mount, `op_job_id=None`), this fails, falls into the coalesce branch, and returns `ok({job_id: None, already: True})` — the rebuild silently never happens. The declared UNAVAILABLE→REBUILD edge is a dead state-machine transition and a real user-facing capability is broken.

## Evidence
```python
claimed = source_ops.try_transition(
    s, source_id, source_ops.SourceState.IDLE,
    source_ops.SourceState.REBUILD_PURGING,
    worker_id=worker_id, job_id=None,
    lease_seconds=_REBUILD_LEASE_SECONDS)
if not claimed:
    s.commit()
    _, op_job_id = source_ops.current_op(s, source_id)
    return ok({"job_id": op_job_id, "already": True})
```

## Recommended Fix
Claim rebuild through `source_ops.claim(REBUILD)` (which tries both NON_BUSY_STATES) rather than a hardcoded IDLE-only `try_transition`, so an UNAVAILABLE source can recover via rebuild as the transition table intends.

## Effort
S

## Labels
category:architecture, severity:medium, persona:solutions-architect

---

## F20 — Config sprawl: `FRAMEWISE_*` env vars read via `os.environ` in 6 places, bypassing the Settings class

## Summary
Config knobs are read directly through `os.environ` in six modules instead of the pydantic `Settings` class, with at least one default duplicated and prone to drift.

## Location
`backend/framewise/jobs/queue.py:243` (related: `worker/loop.py`, `worker/__main__.py`, `api/app.py`, `media/keyframes.py`, `media/frames.py`, `config.py`)

## Category
Architecture

## Severity
Medium

## Description
`config.py` defines a pydantic `Settings` with `env_prefix='FRAMEWISE_'` as the intended single source of config truth, but `FRAMEWISE_*` values are read directly through `os.environ` in at least six modules. `FRAMEWISE_JOB_LEASE_SECONDS` and its default `'1200'` are duplicated in both `queue.py` and `worker/loop.py`, so the two can drift out of sync, and none of these knobs are discoverable from the `Settings` model. The settings abstraction exists but is not the authority.

## Evidence
```python
lease_seconds = int(os.environ.get("FRAMEWISE_JOB_LEASE_SECONDS", "1200"))
```

## Recommended Fix
Add these knobs (job_lease_seconds, worker_concurrency, ffmpeg_hwaccel, detection floors, frame workers, static_dir) as fields on `Settings` and read them via `get_settings()` everywhere, removing the scattered `os.environ` reads and duplicated defaults.

## Effort
M

## Labels
category:architecture, severity:medium, persona:solutions-architect

---

## F21 — Job-handler registry lives in `worker/`, so domain packages import backwards into the runtime layer

## Summary
Domain handler modules import the register/HANDLERS registry from `framewise.worker`, forming worker↔domain import cycles and pointing the dependency arrow the wrong way.

## Location
`backend/framewise/faces/handlers.py:27` (related: `worker/registry.py`, `worker/launcher.py`, `faces/reference_handler.py`, `media/handlers.py`, `sources/rebuild_handler.py`)

## Category
Architecture

## Severity
Medium

## Description
The `register`/`HANDLERS` registry is defined in `framewise.worker.registry`, and every domain handler module imports from `framewise.worker` to self-register, while `worker/launcher.py` imports those same domain modules to trigger registration. This forms worker↔faces / worker↔media / worker↔sources import cycles and points the dependency arrow the wrong way: the worker is the top-level process orchestrator, so domain code should not depend on it. It works today only because `registry.py` is an accidental leaf (imports just `contracts.enums`).

## Evidence
```python
from framewise.jobs.logs import log_event
from framewise.worker.registry import register
```

## Recommended Fix
Move `register`/`HANDLERS` to a neutral lower layer (e.g. `framewise.jobs.registry`, which already only depends on contracts) so domains depend on jobs, not on the worker runtime, breaking the cycle.

## Effort
S

## Labels
category:architecture, severity:medium, persona:solutions-architect

---

## F22 — Dual-DB JSON payload-extraction SQL copy-pasted across 4 modules including the API router

## Summary
The dialect-branched extraction of a job's payload id is duplicated verbatim across four modules including the API layer, a DRY hazard and a layering leak where the router hand-writes raw SQL over the queue's storage format.

## Location
`backend/framewise/api/routers/sources.py:232` (related: `jobs/queue.py`, `sources/purge.py`, `discovery/rows.py`)

## Category
Architecture

## Severity
Medium

## Description
The dialect-branched extraction of a job's payload id (`payload::jsonb ->> 'video_id'` on Postgres vs `json_extract(payload,'$.video_id')` on SQLite) is duplicated verbatim in `jobs/queue.py` (×2), `sources/purge.py`, and the API router (plus a variant in `discovery/rows.py`). Besides the DRY hazard — a fix or third dialect must touch every copy and they can silently diverge (e.g. one copy omits the `payload IS NOT NULL` guard or the CAST) — the API layer hand-writing raw dialect SQL over the jobs table's storage format is a layering leak.

## Evidence
```python
if dialect == "postgresql":
    probe = (f"payload IS NOT NULL AND (payload::jsonb ->> 'video_id') IS NOT NULL "
             f"AND CAST(payload::jsonb ->> 'video_id' AS INTEGER) IN ({id_list})")
else:  # sqlite (and the test backend)
    probe = f"json_extract(payload, '$.video_id') IN ({id_list})"
```

## Recommended Fix
Extract one helper (e.g. `jobs.queue.payload_int_expr(dialect, key)`) and call it from queue, purge, discovery, and the router so the dual-DB divergence lives in exactly one place.

## Effort
S

## Labels
category:architecture, severity:medium, persona:solutions-architect

---

## F23 — `videos.abs_path` is unindexed though it is the per-file lookup key on every scan (O(N²) rescans)

## Summary
`upsert_video` looks up videos by `abs_path` once per discovered file, but the column is unindexed, turning a rescan of N videos into a full table scan per file — O(N²) overall.

## Location
`backend/framewise/sources/rescan.py:44` (related: `backend/framewise/db/models.py`)

## Category
Data

## Severity
Medium

## Description
`upsert_video` runs `select(Video).where(Video.abs_path == str(path))` once per file discovered by `discover_videos`, i.e. once per file on every SCAN_SOURCE (initial and every rescan/poll). The `Video` model indexes `content_hash` and `thumbnail_sha` but leaves `abs_path` (String, no `index=True`) unindexed, so each lookup is a full table scan of `videos` — turning a rescan of a source with N videos into O(N) work per file, O(N²) overall, worsening as the library grows.

## Evidence
```python
cur = session.scalars(
    select(Video).where(Video.abs_path == str(path)).order_by(Video.id)
).first()
```

## Recommended Fix
Add a plain (non-unique, since duplicate `abs_path` is explicitly tolerated) b-tree index on `videos.abs_path` via an alembic migration, matching the pattern already used for the sha columns in migration `9f3a1c7b2e84`.

## Effort
S

## Labels
category:data, severity:medium, persona:data-engineer

---

## F24 — Progress snapshot filters on unindexed `Job.type` over an ever-growing, unpruned jobs table

## Summary
The frequently-polled progress endpoint scans the whole jobs table filtering on unindexed `Job.type`, and the table is never pruned, so the scan slows every time the library is rescanned.

## Location
`backend/framewise/jobs/progress.py:210` (related: `backend/framewise/db/models.py:188`)

## Category
Data

## Severity
Medium

## Description
`build_progress_snapshot` (backing the frequently-polled processing/progress UI) loads `select(Job).where(Job.type.in_([PROBE, THUMBNAIL, SAMPLE_FRAMES, DETECT_FACES]))` with no status or time bound. `Job`'s only index is `ix_jobs_status_priority (status, priority)`; there is no index on `type` alone, so this is a full sequential scan. Since done/failed jobs are never pruned outside a source's purge, and every video generates 4+ of these rows across its lifetime (plus every rescan), the scan gets slower every time the library is rescanned or grows, on a hot polling path.

## Evidence
```python
jobs = session.execute(
    select(Job).where(Job.type.in_([jt for _, jt in _STEP_CHAIN]))).scalars().all()
```

## Recommended Fix
Add an index on `jobs.type` (or a composite `(type, status)`) via migration, or scope the query to a bounded recent window / the specific video ids being displayed instead of the whole table.

## Effort
S

## Labels
category:data, severity:medium, persona:data-engineer

---

## F25 — `face_clusters.status` (and `person_id`) unindexed despite being the primary filter in 3 hot paths

## Summary
`face_clusters` has no index beyond its PK and `hero_sha`, yet `status == 'unreviewed'` is the WHERE clause for three hot paths (review-queue listing, reference-candidate load, hero computation), each doing a full table scan.

## Location
`backend/framewise/faces/reference_candidates.py:42` (related: `backend/framewise/db/models.py:124`, `api/routers/faces.py`, `faces/hero.py`)

## Category
Data

## Severity
Medium

## Description
`FaceCluster` has no `__table_args__`/index beyond the primary key and `hero_sha`, yet `status == 'unreviewed'` is the WHERE clause for the review-queue listing (`api/routers/faces.py`), `reference_candidates.load_candidates` (run on every MATCH_REFERENCE job), and `hero.compute_cluster_heroes` (run on every RECLUSTER job) — all three do a full table scan of `face_clusters`. `person_id`, used similarly in `assign_online`, `merge.py`'s `_confirmed_person_ids`, and this file's exclude filter, is likewise unindexed.

## Evidence
```python
stmt = select(FaceCluster).where(FaceCluster.status == "unreviewed")
if exclude_person_id is not None:
    stmt = stmt.where(
        (FaceCluster.person_id.is_(None)) | (FaceCluster.person_id != exclude_person_id)
    )
clusters = session.scalars(stmt).all()
```

## Recommended Fix
Add an index on `face_clusters.status` (and consider one on `person_id`) via an alembic migration.

## Effort
S

## Labels
category:data, severity:medium, persona:data-engineer

---

## F26 — `compute_cluster_heroes` re-decodes full frames every pass and retries permanently-hero-less clusters forever

## Summary
`compute_cluster_heroes` re-decodes full-resolution detection frames for up to 5 candidates of every unreviewed cluster on each recluster pass, and re-attempts clusters whose candidates are all unreadable forever with no failure marker or backoff.

## Location
`backend/framewise/faces/hero.py:110` and `backend/framewise/faces/hero.py:130`

## Category
Performance

## Severity
Medium

## Description
The recluster tail calls `compute_cluster_heroes` over ALL clusters with `status='unreviewed' AND hero_sha IS NULL` — not just clusters created by this pass. `pick_hero` loads each candidate face's full detection frame with `cv2.imread` (full-resolution JPEG decode) for up to `TOP_K=5` candidates per cluster plus `s.get(DetectionFrame)` and a Laplacian sharpness pass. For a batch creating thousands of new clusters this is thousands of full-frame disk reads/decodes on the single serialized recluster worker. Worse, a cluster whose candidate frames are all purged/unreadable never gets a `hero_sha`, so it is re-selected and re-attempted on every future recluster run with no failure marker or backoff — unbounded work growing with the number of permanently-hero-less clusters.

## Evidence
```python
for f in _candidates(s, cluster.id):
    fr = s.get(DetectionFrame, f.frame_id)
    if fr is None:
        continue
    img = cv2.imread(str(artifact_path(DATA_DIR, ArtifactKind.DETECTION, fr.image_sha)))
...
for c in s.scalars(select(FaceCluster).where(FaceCluster.status == "unreviewed",
                                             FaceCluster.hero_sha.is_(None))):
    res = pick_hero(s, c)
    if res is not None:
        c.hero_face_id, c.hero_sha = res
```

## Recommended Fix
Batch-load candidate `DetectionFrame` rows and group candidate faces by frame so each detection frame is imread/decoded at most once per pass; short-circuit as soon as a sharp-enough candidate is found; and record a failure marker (or last-attempted timestamp) on a cluster whose `pick_hero` returns None so subsequent runs skip it.

## Effort
M

## Labels
category:performance, severity:medium, persona:performance-engineer

---

## F27 — `assign_online` computes per-person max via a per-face Python loop of boolean-mask reductions

## Summary
For each unassigned face, `assign_online` loops over every person doing a boolean-masked `.max()`, allocating a full-length mask per person per face — the exact pattern already vectorized elsewhere in the codebase.

## Location
`backend/framewise/faces/cluster.py:79` (related: `backend/framewise/faces/merge.py:108`)

## Category
Performance

## Severity
Medium

## Description
For each unassigned face in a video, `assign_online` does `rep_mat @ vec` then loops over every person doing `sims[owner == i].max()`, allocating a full-length boolean mask over all reps for every person for every face — O(faces × persons × total_reps) with per-iteration numpy allocation. `auto_merge_persons` already solved the identical problem with `np.maximum.reduceat` segment-max, but this hot per-video path was not given the same treatment.

## Evidence
```python
for i in range(len(pids)):
    ps = float(sims[owner == i].max())
    if ps >= best_sim:
        best_i, best_sim = i, ps
```

## Recommended Fix
Replace the per-person masked max with a single `np.maximum.reduceat` over precomputed segment offsets (mirroring `auto_merge_persons`) to get the per-person max in one vectorized call.

## Effort
S

## Labels
category:performance, severity:medium, persona:performance-engineer

---

## F28 — `RemoteBackend` builds a fresh `httpx.Client` (no keep-alive) on every frame batch

## Summary
`RemoteBackend.process_frames` constructs and closes a new `httpx.Client` per call, opening ~13 fresh TCP/TLS connections per video with no pooling — costly over the SSH tunnel to the remote GPU box.

## Location
`backend/framewise/faces/inference.py:66` (related: `backend/framewise/faces/handlers.py:50`)

## Category
Performance

## Severity
Medium

## Description
When `resolve_backend`/`backend_for` constructs a `RemoteBackend`, no client is injected, so `process_frames` creates and closes a new `httpx.Client` per call. `detect_faces` calls `process_frames` once per `batch_size` chunk of frames, so a 200-frame video at batch 16 opens ~13 fresh TCP/TLS connections with no pooling — repeated across every video and, in the live deployment, tunnelled to the remote GPU box where connection setup latency is non-trivial.

## Evidence
```python
owned = self._client is None
client = self._client or httpx.Client(base_url=self.base_url, timeout=self.timeout)
try:
    resp = client.post("/v1/process-frames", files=files, headers=headers)
```

## Recommended Fix
Lazily create one `httpx.Client` on the `RemoteBackend` instance and reuse it across all `process_frames` calls for the job's lifetime (close it when the backend is discarded), so batches of a video share a keep-alive connection.

## Effort
S

## Labels
category:performance, severity:medium, persona:performance-engineer

---

## F29 — Review landing loads the entire backlog and renders it unvirtualized

## Summary
The review landing auto-pages the whole unreviewed-cluster backlog into memory on mount and renders it as one DOM tile per cluster with no windowing, unlike the virtualized People/FaceGrid views.

## Location
`frontend/src/components/ReviewGroupGrid.tsx:45` (related: `frontend/src/hooks/queries/review.ts:59`)

## Category
Performance

## Severity
Medium

## Description
`useReviewQueue` drives an auto-page-all effect that keeps calling `fetchNextPage` while `hasNextPage`, loading the entire unreviewed-cluster backlog (each page triggering the heavy `review_list` backend, see F07) before the user does anything. `ReviewGroupGrid` then maps `items` directly into a plain CSS grid with no windowing — every cluster mounts a button + image tile at once. People.tsx and FaceGrid.tsx already use the project's `VirtualGrid`; the review landing is the one large list that does not. At thousands of clusters this is a large client memory footprint plus thousands of DOM nodes, causing slow first paint and scroll jank.

## Evidence
```tsx
// ReviewGroupGrid.tsx
<div ... className="grid gap-3 [grid-template-columns:repeat(auto-fill,minmax(140px,1fr))]">
  {items.map((it) => (
    <ReviewGroupTile key={it.cluster_id} item={it} ... />
  ))}

// hooks/queries/review.ts
useEffect(() => {
  if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
}, [hasNextPage, isFetchingNextPage, fetchNextPage]);
```

## Recommended Fix
Render the review tiles through `VirtualGrid` (as People/FaceGrid do) and page on demand as the user scrolls/navigates rather than exhaustively prefetching the whole backlog; keep prev/next as a pointer over loaded pages with lookahead prefetch.

## Effort
M

## Labels
category:performance, severity:medium, persona:performance-engineer

---

## F30 — `Review.tsx` is a 780-line component held together by six render-phase ref-guarded state-sync hacks

## Summary
`Review.tsx` owns 10+ `useState` plus five ref-guarded render-phase "if changed then setState" blocks to keep pointer/pagination/selection consistent, making the cross-field invariants implicit and fragile.

## Location
`frontend/src/app/Review.tsx:104`

## Category
Code Smell

## Severity
Medium

## Description
`Review.tsx` owns 10+ pieces of `useState` plus five separate ref-guarded `if (ref.current !== X) { ref.current = X; setState(...) }` blocks (safePointer 104-106, cidRef 116-119, pageKeyRef 140-144, safeFacesPage/safeVideosPage 148-152, selPersonRef 246-249) to keep pointer/expanded/pagination/selection state consistent across queue changes. This is an unusually dense concentration of coupled, order-sensitive state for one component — modifying any one nav/selection flow risks breaking another because the interactions are implicit in ref comparisons rather than explicit in a reducer or sub-hook.

## Evidence
```tsx
const safePointer =
    items.length === 0 ? 0 : Math.min(pointer, items.length - 1);
  if (pointer !== safePointer) setPointer(safePointer);
  ...
  const pageKeyRef = useRef(cid);
  if (pageKeyRef.current !== cid) {
    pageKeyRef.current = cid;
    setFacesPage(1);
    setVideosPage(1);
  }
```

## Recommended Fix
Extract the queue-navigation state (pointer/expanded/skip/selection) into a dedicated `useReviewNavigation` hook or `useReducer` so the cross-field invariants are enforced in one place instead of five parallel ref-guards.

## Effort
L

## Labels
category:code-smell, severity:medium, persona:senior-software-engineer

---

## F31 — ReviewError→HTTP mapping (`_review_err`) duplicated verbatim between `people.py` and `faces.py`

## Summary
`people.py`'s `_review_err` is a byte-for-byte copy of `faces.py`'s `_err`, so a change to the error-code mapping would likely update only one and leave the routers with inconsistent HTTP semantics.

## Location
`backend/framewise/api/routers/people.py:23` (related: `backend/framewise/api/routers/faces.py`)

## Category
Code Smell

## Severity
Medium

## Description
`people.py`'s `_review_err` is a byte-for-byte copy of `faces.py`'s `_err` (same status-code mapping for cluster_superseded/not_found/review_error), down to the docstring admitting "Mirrors `faces._err`". It even re-imports `error as _error` locally even though `error` is already imported at module scope. If the mapping needs a new error code, only one copy is likely to be updated, leaving the two routers with inconsistent HTTP semantics for the same underlying ReviewError.

## Evidence
```python
def _review_err(exc):
    """Map a ReviewError to an envelope response ... Mirrors `faces._err`."""
    from framewise.contracts.envelope import error as _error
    msg = str(exc)
    if "cluster_superseded" in msg:
        return JSONResponse(_error("cluster_superseded", msg), status_code=409)
    if "not found" in msg:
        return JSONResponse(_error("not_found", msg), status_code=404)
    return JSONResponse(_error("review_error", msg), status_code=400)
```

## Recommended Fix
Move this mapping into `faces/review.py` (next to `ReviewError`) as a single shared `review_error_response(exc)` helper and import it from both routers.

## Effort
S

## Labels
category:code-smell, severity:medium, persona:senior-software-engineer

---

## F32 — `_safe_decode_cursor` defined identically in `videos.py` and `faces.py`

## Summary
The same 8-line pagination-cursor decoder is defined independently in two routers instead of living once beside `decode_cursor`, so a policy change must touch both and could miss one.

## Location
`backend/framewise/api/routers/videos.py:59` (related: `backend/framewise/api/routers/faces.py`, `contracts/envelope.py`)

## Category
Code Smell

## Severity
Medium

## Description
The exact same 8-line `_safe_decode_cursor` function (decode a pagination cursor, return 0 on any invalid input) is defined independently in both `api/routers/videos.py` and `api/routers/faces.py`, instead of living once beside `decode_cursor` in `contracts/envelope.py` where the equivalent None-fallback logic already exists. A future change to the invalid-cursor policy (e.g. logging malformed cursors) would need to be made in two places and could easily be missed in one.

## Evidence
```python
def _safe_decode_cursor(cursor: str | None) -> int:
    """Decode a pagination cursor, returning 0 on any invalid input."""
    if cursor is None:
        return 0
    try:
        result = decode_cursor(cursor)
        return result if result is not None else 0
    except Exception:
        return 0
```

## Recommended Fix
Delete both router-local copies and add a single `safe_decode_cursor` to `contracts/envelope.py`, imported by both routers.

## Effort
S

## Labels
category:code-smell, severity:medium, persona:senior-software-engineer

---

## F33 — Envelope error-unwrap logic copy-pasted across all five HTTP verb helpers

## Summary
`apiGet`/`apiPost`/`apiPut`/`apiDelete`/`apiUpload` each repeat the identical error-unwrap block, so any change to error surfacing must be made in all five in lockstep.

## Location
`frontend/src/lib/api/client.ts:43`

## Category
Code Smell

## Severity
Medium

## Description
`apiGet`, `apiPost`, `apiPut`, `apiDelete`, and `apiUpload` each repeat the identical five-line `if (!body.ok) throw new ApiError(...)` block after `parseJson`. Any change to how API errors are surfaced (attaching response headers, retry hints, a different fallback message) requires editing all five in lockstep; it would be easy to update four and miss the fifth.

## Evidence
```ts
export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`);
  const body = await parseJson(res);
  if (!body.ok)
    throw new ApiError(
      body.error?.code ?? "error",
      body.error?.message ?? "request failed",
      res.status,
    );
  return body.data as T;
}
```

## Recommended Fix
Factor the fetch+parseJson+unwrap sequence into one internal `request(method, path, opts)` helper that the five exported functions call with different verbs/bodies.

## Effort
S

## Labels
category:code-smell, severity:medium, persona:senior-software-engineer

---

## F34 — URL↔filter-state translation (`videoFilters.ts`) has zero test coverage

## Summary
`filtersFromParams` drives every bookmarkable filter/search/sort state in the app but has no tests, so a regression (e.g. NaN leaking through) would silently corrupt filtered URLs with nothing failing.

## Location
`frontend/src/lib/videoFilters.ts:56`

## Category
Code Smell

## Severity
Medium

## Description
`filtersFromParams` (and helpers `parseInts`/`parseStrings`/`parseNum`/`parseSort`) is the sole logic mapping the Library/Home URL query string into `VideoFilters` — it drives every bookmarkable filter/search/sort state. No `__tests__` file exists for `videoFilters.ts` and no app-level test exercises malformed inputs (`size_min=abc`, `sort=bogus`, trailing commas in `people=`). A regression here (e.g. NaN leaking through `parseNum`) would silently corrupt every filtered/bookmarked URL without any test failing.

## Evidence
```ts
export function filtersFromParams(params: URLSearchParams): VideoFilters {
  const people = parseInts(params.get("people"));
  const clusters = parseInts(params.get("clusters"));
  const match: MatchMode = params.get("match") === "OR" ? "OR" : "AND";
  return { people, clusters, match, q: params.get("q") ?? "",
    filetype: parseStrings(params.get("filetype")),
    size_min: parseNum(params.get("size_min")),
    size_max: parseNum(params.get("size_max")),
    sort: parseSort(params.get("sort")) };
}
```

## Recommended Fix
Add `frontend/src/lib/__tests__/videoFilters.test.ts` covering empty/malformed/out-of-range query params and round-tripping `filtersFromParams` against real URLs used by Library.tsx and Home.tsx.

## Effort
S

## Labels
category:code-smell, severity:medium, persona:senior-software-engineer

---

## F35 — `fetchActivity` promise chains have no `.catch` — unhandled rejection on every idle/reconnect poll

## Summary
All three `fetchActivity(...).then()` call sites omit `.catch`, so a failed one-shot activity fetch becomes an unhandled promise rejection on every idle/reconnect poll, and the path is untested.

## Location
`frontend/src/lib/useActivityStream.ts:68` (also lines 86, 92)

## Category
Correctness

## Severity
Medium

## Description
All three call sites of `fetchActivity(...).then(...)` (idle-poll at 68, EventSource `onerror` fallback at 86, no-EventSource fallback at 92) omit a `.catch`. If the one-shot `/api/activity` fetch throws (network drop, non-2xx, malformed JSON via `ApiError`), it becomes an unhandled promise rejection on every poll while idle or reconnecting, and `useActivityStream.test.tsx` has no test simulating `fetchActivity` rejecting, so the path is both unguarded and unverified.

## Evidence
```ts
if (!active) {
  setState((prev) => ({ ...prev, connected: false }));
  void fetchActivity(lastId.current).then(
    (s) => !cancelled && apply(s, false),
  );
  return () => { cancelled = true; };
}
```

## Recommended Fix
Add a `.catch(() => {})` (or set `connected:false` / surface a toast) on all three `fetchActivity` calls, and add a test that rejects the mocked `fetchActivity` to confirm the hook doesn't throw an unhandled rejection.

## Effort
S

## Labels
category:correctness, severity:medium, persona:senior-software-engineer

---

## F36 — Bearer-token comparison in mlservice is not constant-time (timing side channel)

## Summary
`require_token` compares the Authorization header with `!=`, which short-circuits on the first differing byte and leaks token bytes via response timing.

## Location
`backend/framewise/mlservice/app.py:18`

## Category
Security

## Severity
Low

## Description
`require_token` compares the Authorization header to the expected value with Python's `!=`, which short-circuits on the first differing byte and leaks token bytes via response timing. Because the ML endpoint's only auth is this shared secret and (per F16) may be reachable over a network, a timing oracle could aid token recovery. Quick win.

## Evidence
```python
def require_token(authorization: str = Header(default="")) -> None:
    token = get_settings().ml_remote_token
    if not token or authorization != f"Bearer {token}":
        raise HTTPException(status_code=401, detail="missing or invalid token")
```

## Recommended Fix
Compare with `hmac.compare_digest(authorization, f"Bearer {token}")` after the empty-token guard.

## Effort
S

## Labels
category:security, severity:low, persona:cybersecurity-engineer

---

## F37 — Hardcoded default Postgres credentials (framewise/framewise) in shipped docker-compose

## Summary
The compose hardcodes `POSTGRES_PASSWORD: framewise` and embeds `framewise:framewise` in the DATABASE_URL; a well-known default becomes an immediate compromise if the port mapping is ever widened.

## Location
`docker/docker-compose.yml:7`

## Category
Security

## Severity
Low

## Description
The compose sets `POSTGRES_PASSWORD: framewise` and embeds `framewise:framewise` in `FRAMEWISE_DATABASE_URL`. The DB port is loopback-bound (`127.0.0.1:5432`) so exposure is limited today, but a well-known default credential becomes an immediate compromise if the port mapping is ever widened or the stack is copied to a shared host. It also normalizes committing predictable secrets. Quick win.

## Evidence
```yaml
      POSTGRES_PASSWORD: framewise
...
      FRAMEWISE_DATABASE_URL: postgresql+psycopg://framewise:framewise@db:5432/framewise
```

## Recommended Fix
Parameterize the DB password via a required env var (e.g. `${POSTGRES_PASSWORD:?}`) in `docker/.env` and reference it in both `POSTGRES_PASSWORD` and the DATABASE_URL rather than hardcoding a shared default.

## Effort
S

## Labels
category:security, severity:low, persona:cybersecurity-engineer

---

## F38 — Stale auto-generated `frontend/src/lib/api/types.ts` is dead code (zero importers)

## Summary
A file labeled "auto-generated, do not edit" has never been regenerated, covers only a handful of early endpoints, and is imported nowhere — a trap for a developer trusting the label.

## Location
`frontend/src/lib/api/types.ts:1`

## Category
Code Smell

## Severity
Low

## Description
`types.ts` is labeled "auto-generated by openapi-typescript — do not make direct changes" but has never been regenerated since introduced (commit 290f9ab) and covers only a handful of very early endpoints (no `/people/references`, `/clustering/quality`, `/sources/{id}` rebuild-progress, etc.). It is not imported anywhere — the app uses the hand-written `models.ts` + `client.ts`. A developer trusting the "auto-generated" label could wire new code against these stale, incomplete types. Quick win. (See F14 for the broader contract-enforcement fix.)

## Evidence
```ts
/**
 * This file was auto-generated by openapi-typescript.
 * Do not make direct changes to the file.
 */
export interface paths {
  "/api/health": { ... }
  "/api/jobs/noop": { ... }
```

## Recommended Fix
Delete `frontend/src/lib/api/types.ts` (zero importers), or wire it into an actual codegen script + CI check if the intent was to keep it in sync with the FastAPI schema.

## Effort
S

## Labels
category:code-smell, severity:low, persona:senior-software-engineer

---

## F39 — `upload_reference` is `async def` but performs synchronous DB commits + file write, blocking the event loop

## Summary
`upload_reference` is declared async but runs synchronous DB sessions/commits and a file write directly on the event loop, stalling all other async requests for the duration.

## Location
`backend/framewise/api/routers/people.py:105`

## Category
Performance

## Severity
Low

## Description
`upload_reference` is declared `async` (to await the capped upload stream) but then runs three synchronous blocking operations on the event loop: a `reap_unattached_references` transaction + commit, and `reference_store.write_pending` (synchronous file write) plus another session commit. While these run, no other async request on the worker can progress. Unlike the sync-def routers (run in a threadpool) or `progress_stream` (which wraps its snapshot in `run_in_threadpool`), this handler stalls the loop for the DB work and disk write. Quick win.

## Evidence
```python
async def upload_reference(request: Request):
    ...
    with make_session_factory(get_engine())() as s:
        reap_unattached_references(s, data_dir=data_dir)
        s.commit()
    ...
        reference_store.write_pending(data_dir, ref.id, raw)
        enqueue(s, JobType.EMBED_REFERENCE, {"reference_id": ref.id})
        ref_id = ref.id
        s.commit()
```

## Recommended Fix
Offload the synchronous DB/file blocks with `fastapi.concurrency.run_in_threadpool` (as `progress_stream` already does for its snapshot), keeping only the awaited upload read on the event loop.

## Effort
S

## Labels
category:performance, severity:low, persona:performance-engineer
