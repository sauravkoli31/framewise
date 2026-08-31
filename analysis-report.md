# Framewise — Deep-Dive Analysis & Review Report

**Branch:** `feat/face-system-review` · **Date:** 2026-07-11 · **Repo:** `sauravkoli31/framewise` (private)

Five parallel persona subagents (Cybersecurity, Senior Software Engineer, Solutions Architect, Data Engineer, Performance Engineer) reviewed disjoint domains of the codebase read-only, each citing concrete `file:line` evidence and verifying findings against the current checkout. This report consolidates their **44 raw findings** into **39 distinct issues** after deduplication, drops two sub-Medium non-quick-wins, and ranks the top 5 to fix first.

---

## Methodology & scope

| Persona | Model | Domain | Raw findings |
|---|---|---|---|
| Cybersecurity Engineer | Opus | Auth, injection, secrets, input validation, SSRF, deserialization, deps | 8 |
| Senior Software Engineer | Sonnet | Code smells, dead code, error handling, test gaps, maintainability | 9 |
| Solutions Architect | Opus | Module boundaries, coupling, contract drift, scalability-by-design | 8 |
| Data Engineer | Sonnet | Pipeline correctness, races, query/index efficiency, schema, txns | 9 |
| Performance Engineer | Opus | N+1, blocking I/O, hot-path algorithmics, memory, allocations | 10 |

**Deduplication / pruning applied:**
- **Merged** cyber SSRF-token-exfil + unauth-ml-config-repoint → one *ml-config auth* issue (same router, same fix PR). *(F12)*
- **Merged** perf `compute_cluster_heroes` full-frame decode + data `compute_cluster_heroes` unbounded-retry → one *hero recomputation* issue (same function). *(F26)*
- **Merged** perf `ReviewGroupGrid` unvirtualized + perf `useReviewQueue` fetch-all-pages → one *review landing loads+renders whole backlog* issue (coupled fix). *(F29)*
- **Dropped** (Low severity, not quick wins, per constraint): architect "singleton maintenance sweeps run on every worker" and data "action_log has no pruning / leading-wildcard LIKE." Both are recorded here for the backlog but were not turned into issues.
- **Kept related-but-distinct:** the `recluster` transaction-lock issue (data) and the `recluster` singleton-design issue (architecture) attack the same code region from different angles with different fixes, so both remain.

---

## Top 5 to fix first (ranked by severity × effort × blast radius)

> Ranking favors high severity, low effort, and wide blast radius. The two Criticals are deterministic pipeline-stall bugs with tiny fixes — fix them before anything else.

### 1. `auto_merge` deletes a Person still referenced by `person_references`, deadlocking every future RECLUSTER — **Critical / S**
`backend/framewise/faces/merge.py:80`. A person with an attached reference but no confirmed clusters can be chosen as the losing side of an auto-merge. `session.delete(p)` then raises an FK `IntegrityError` (SQLite `PRAGMA foreign_keys=ON` / Postgres `RESTRICT`), rolling back the whole recluster transaction. Because the same faces produce the same merge decision on retry, **every** future coalesced RECLUSTER fails — and RECLUSTER is the only thing that flips `Video.status` from `CLUSTERING`→`READY`, so all video processing stalls until manual intervention. Fix (S): reassign/null `person_references.person_id` for gone persons before deleting them.

### 2. Rescanning an already-processed video crashes on an FK violation and marks it FAILED — **Critical / S**
`backend/framewise/media/handlers.py:382`. `sample_frames_video` deletes `DetectionFrame` rows before re-sampling, but existing `Face` rows still reference them via `frame_id` (no `ondelete`, FKs enforced). Stale `Face` cleanup only happens later inside `DETECT_FACES`, so an mtime-triggered rescan of any previously-`READY` video always fails with `IntegrityError`, gets rolled back, and is marked `FAILED`. Fix (S): delete this video's `Face` rows before the `DetectionFrame` delete, or add `ondelete='CASCADE'` on `faces.frame_id`.

### 3. `recluster_job` holds one uncommitted transaction across clustering + merge + hero image I/O — **High / M**
`backend/framewise/faces/handlers.py:108`. On the default SQLite backend, the first write inside `recluster()` takes the reserved write lock and holds it through `auto_merge_persons()` and `compute_cluster_heroes()` (which does per-candidate `cv2.imread`/`imencode` disk I/O) until a single final commit. Any concurrent `DETECT_FACES`/`EMBED_REFERENCE`/`PROBE` write blocks for `busy_timeout` and then fails `database is locked` once the O(N²) clustering + hero I/O exceeds it. Fix (M): commit after `recluster()` and after `auto_merge_persons()`; batch hero computation into periodically-committed slices.

### 4. `recluster` cluster-assembly loop scans the full label list twice per cluster — O(K·N) — **High / S (quick win)**
`backend/framewise/faces/cluster.py:140`. For every kept label the code rebuilds member and row-index lists with two full comprehensions over `ids`/`labels`. At tens of thousands of unassigned faces × thousands of clusters this is ~10⁹ Python iterations, entirely avoidable. Fix (S): one O(N) pass building `label → [row indices]` with a `defaultdict`, then slice `mat` once per label. This is the highest-leverage quick win against the known recluster bottleneck.

### 5. No React error boundary anywhere — any render exception blanks the whole app — **High / S (quick win)**
`frontend/src/main.tsx:12`. The tree mounts with only Theme/Query/Router providers; there is no `ErrorBoundary`, `componentDidCatch`, or router `errorElement`. A single null-deref on an unexpected API shape in a leaf (People/Review) unmounts the entire app to a white screen instead of degrading one panel. Fix (S): add a top-level `ErrorBoundary` around `RouterProvider` (or per-route `errorElement`).

**Honorable mentions just outside the top 5:** F06 (no job-lease renewal → double-processing under concurrency, High), F10/F11 (no real authentication — High in absolute terms, de-rated only because the app is local-first single-user; becomes Critical the moment the port is exposed on a LAN), F13 (`ClusterStatus` enum defined but every call site uses raw strings).

---

## Full findings (prioritized)

Severity legend: 🔴 Critical · 🟠 High · 🟡 Medium · ⚪ Low(quick-win). QW = quick win.

### 🔴 Critical

| ID | File:line | Issue | Cat | Effort | Persona |
|---|---|---|---|---|---|
| F01 | `faces/merge.py:80` | `auto_merge` deletes a Person still referenced by `person_references` → FK error rolls back and permanently stalls every future RECLUSTER | Correctness | S·QW | data |
| F02 | `media/handlers.py:382` | Rescan of a processed video deletes `DetectionFrame` while `Face.frame_id` still references it → FK crash marks the video FAILED | Correctness | S·QW | data |

### 🟠 High

| ID | File:line | Issue | Cat | Effort | Persona |
|---|---|---|---|---|---|
| F03 | `faces/handlers.py:108` | `recluster_job` holds one SQLite write lock across clustering + merge + hero I/O → concurrent writers hit `database is locked` | Data | M | data |
| F04 | `faces/cluster.py:140` | recluster cluster-assembly loop is O(K·N) (double full scan per cluster) | Performance | S·QW | performance |
| F05 | `frontend/src/main.tsx:12` | No React error boundary → any render exception blanks the whole app | Correctness | S·QW | sse |
| F06 | `faces/reference_search_handler.py:27` | RECLUSTER & MATCH_REFERENCE never renew their job lease → reclaim can double-process them concurrently | Correctness | M | data |
| F07 | `api/routers/faces.py:128` | `review_list` N+1 (per-cluster count + per-medoid `s.get`) × frontend auto-paging the whole backlog | Performance | M | performance |
| F08 | `faces/cluster.py:55` | `person_representatives` reloads every embedding + refits KMeans per person on every `detect_faces` job, uncached | Performance | M | performance |
| F09 | `faces/core.py:30` | `greedy_threshold_labels` is a pure-Python O(N·K·DIM) loop recomputing the centroid norm every comparison | Performance | M | performance |
| F10 | `config.py:17` | Documented `FRAMEWISE_PASSWORD_HASH` auth is never implemented — app has no authentication at all | Security | M | cyber |
| F11 | `api/security.py:18` | `HostOriginGuard` Host allowlist is spoofable and absent-Origin mutations pass → no real auth once bound beyond loopback | Security | M | cyber |
| F12 | `api/routers/ml_config.py:39` | Unauthenticated ml-config PUT/`/test` lets any caller repoint inference to an attacker host (exfiltrating video frames), plus SSRF + bearer-token exfiltration | Security | M | cyber |
| F13 | `faces/review.py:98` | `ClusterStatus` enum exists but every call site (~10) uses raw string literals against an untyped column → a typo silently corrupts the review queue | Code Smell | M | sse |
| F14 | `backend/tests/test_contract.py:85` | Committed `openapi.json` has drifted (27 documented vs 50 served paths); the contract test validates the app against itself, nothing enforces the committed schema or the hand-written frontend types | Architecture | M | architect |

### 🟡 Medium

| ID | File:line | Issue | Cat | Effort | Persona |
|---|---|---|---|---|---|
| F15 | `faces/reference_handler.py:101` | Decompression-bomb: pixel/dimension caps enforced only after `cv2.imdecode` fully allocates the image (same pattern in `mlservice/app.py`) | Security | M | cyber |
| F16 | `docker/docker-compose.ml.yml:11` | ML service published on `0.0.0.0:8001` over plaintext HTTP → bearer token + video frames sniffable | Security | S·QW | cyber |
| F17 | `faces/handlers.py:118` | RECLUSTER is a library-wide singleton (global coalesce + advisory lock + global CLUSTERING→READY flip) capping clustering at one worker | Architecture | L | architect |
| F18 | `faces/inference.py:84` | Remote-ML wire contract hand-duplicated on both sides instead of living in `contracts/` → rename breaks remote inference with a bare KeyError | Architecture | M | architect |
| F19 | `api/routers/sources.py:335` | Rebuild claims IDLE→REBUILD via hardcoded `try_transition`, so the declared UNAVAILABLE→REBUILD edge is dead and offline-mount sources are un-rebuildable | Architecture | S·QW | architect |
| F20 | `jobs/queue.py:243` | Config sprawl: `FRAMEWISE_*` env vars read via `os.environ` in 6 places (lease-seconds default duplicated) bypassing the `Settings` class | Architecture | M·QW | architect |
| F21 | `faces/handlers.py:27` | Job-handler registry lives in `worker/`, so domain packages import backwards into the process-runtime layer → package import cycles | Architecture | S·QW | architect |
| F22 | `api/routers/sources.py:232` | Dual-DB JSON payload-extraction SQL copy-pasted across 4 modules incl. the API router (layering leak + divergence risk) | Architecture | S·QW | architect |
| F23 | `sources/rescan.py:44` | `videos.abs_path` unindexed though it is the per-file lookup key on every scan → O(N²) rescans | Data | S·QW | data |
| F24 | `jobs/progress.py:210` | Frequently-polled progress snapshot filters on unindexed `Job.type` over an unpruned, ever-growing jobs table | Data | S·QW | data |
| F25 | `faces/reference_candidates.py:42` | `face_clusters.status` (and `person_id`) unindexed despite being the primary filter in 3 hot call sites | Data | S·QW | data |
| F26 | `faces/hero.py:110` | `compute_cluster_heroes` re-decodes full detection frames for up to 5 candidates of every unreviewed cluster each pass AND retries permanently-hero-less clusters forever | Performance | M | performance |
| F27 | `faces/cluster.py:79` | `assign_online` computes per-person max via a Python loop of boolean-mask reductions per face (fix already exists in `auto_merge_persons`) | Performance | S·QW | performance |
| F28 | `faces/inference.py:66` | `RemoteBackend` builds a fresh `httpx.Client` (no keep-alive) on every frame batch → ~13 fresh TLS connections per video, tunnelled to remote GPU | Performance | S·QW | performance |
| F29 | `components/ReviewGroupGrid.tsx:45` | Review landing loads the entire backlog (`useReviewQueue` auto-pages to exhaustion) and renders it unvirtualized (a DOM tile per cluster) | Performance | M | performance |
| F30 | `frontend/src/app/Review.tsx:104` | 780-line component held together by six manual render-phase ref-guarded state-sync hacks | Code Smell | L | sse |
| F31 | `api/routers/people.py:23` | `_review_err` is a byte-for-byte copy of `faces._err` (ReviewError→HTTP mapping) | Code Smell | S·QW | sse |
| F32 | `api/routers/videos.py:59` | `_safe_decode_cursor` defined identically in `videos.py` and `faces.py` | Code Smell | S·QW | sse |
| F33 | `frontend/src/lib/api/client.ts:43` | Envelope error-unwrap block copy-pasted across all five HTTP verb helpers | Code Smell | S·QW | sse |
| F34 | `frontend/src/lib/videoFilters.ts:56` | URL↔filter-state translation (drives every bookmarkable filter/search/sort) has zero test coverage | Code Smell | S·QW | sse |
| F35 | `frontend/src/lib/useActivityStream.ts:68` | All three `fetchActivity(...).then()` chains omit `.catch` → unhandled rejection on every idle/reconnect poll; failure path untested | Correctness | S·QW | sse |

### ⚪ Low (quick wins only — sub-Medium included per constraint)

| ID | File:line | Issue | Cat | Effort | Persona |
|---|---|---|---|---|---|
| F36 | `mlservice/app.py:18` | Bearer-token comparison uses `!=` (not constant-time) → timing side channel | Security | S·QW | cyber |
| F37 | `docker/docker-compose.yml:7` | Hardcoded default Postgres credentials (`framewise`/`framewise`) in shipped compose | Security | S·QW | cyber |
| F38 | `frontend/src/lib/api/types.ts:1` | Stale auto-generated OpenAPI types file is dead code (zero importers), mislabeled "do not edit" | Code Smell | S·QW | sse |
| F39 | `api/routers/people.py:105` | `upload_reference` is `async def` but runs synchronous DB commits + file write, blocking the event loop | Performance | S·QW | performance |

---

## Dropped (recorded, not filed)

- **Singleton maintenance sweeps run on every worker** (`worker/loop.py:118`, architect, Low, not a quick win) — reap/GC/stale-op reclaim run N× under `FRAMEWISE_WORKER_CONCURRENCY=N`; correctness preserved by the sweepers' own guards. Better filed later as a leader-election / queued-maintenance refactor.
- **`action_log` has no pruning and `undo()` uses a leading-wildcard LIKE** (`faces/review.py:414`, data, Low, not a quick win) — unbounded table growth + non-indexable lookup; defer until table size is observed to matter.

---

## Notes on severity calibration

Framewise is a **local-first, single-user** application. The auth findings (F10, F11, F12) are rated **High** rather than Critical because in the default loopback deployment there is no remote attacker. However, `make api API_HOST=0.0.0.0` is a documented supported override, and the moment the port is bound to a LAN these become **Critical**: every mutating and biometric-read endpoint is fully open, and F12 additionally allows silent exfiltration of the user's private video frames to an attacker-controlled inference host. Treat the auth cluster as a single "before you expose this on a network" gate.
