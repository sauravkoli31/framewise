# Phase 0 — Handoff & Known Issues

**Status:** ✅ Complete. Branch `framewise-foundation`. `make phase0` all-green
(backend 65 tests + 3 subtests, frontend 11, Playwright e2e, docker-smoke, egress).

This document records (a) contract decisions made during implementation that
**supersede or clarify** the design spec, and (b) the carry-forward debt and
not-yet-frozen contracts each module-plan agent must address **as the first
items of their plan**, before building features. The final whole-implementation
review judged the foundation **READY WITH CAVEATS**; these are the caveats.

---

## Contract decisions (supersede the spec where noted)

1. **`GET /api/jobs/summary` totals shape = job statuses.** Canonical shape is
   `{queued, running, done, failed}` (now enforced by the `SummaryEnvelope`
   Pydantic `response_model`, so `openapi.json` and the generated TS types are
   concrete). The design spec §12 wrote `{processing, ready, preview_only}` —
   that conflated *job* status with *video-card* status. The card-status counts
   (`processing/ready/preview_only`) belong on a separate `GET /videos` summary
   that Agent C/D will add. Do not build the jobs drawer against the spec's
   shape.

2. **Job `attempts` accounting.** `claim_next` increments `attempts`;
   `reclaim_orphans` only resets `status` (it does NOT increment, contrary to
   the spec's note). This counts *actual processing attempts* once each and is
   bounded by `max_attempts` — validated by the concurrency review. Keep this
   semantics.

3. **Response envelope is typed per-route.** The pattern is: define
   `<Name>Data` + `<Name>Envelope(BaseModel){ok:bool; data:<Name>Data}` and
   attach `response_model=`. Every new route MUST do this so the OpenAPI/TS
   contract stays concrete (see `api/routers/jobs.py` for the template).

4. **Content-addressed artifacts use SHA-256.** Use the shared
   `framewise.contracts.identity.sha256_file(path)` helper (64-hex) — do NOT
   reimplement hashing. `artifact_path()` validates the same format.

---

## Carry-forward by module agent (do these FIRST)

### Agent A — sources + media

**Plan 1 delivered** (branch `framewise-sources-media`):
- Recursive video discovery by extension (`sources/walk.py`)
- FFprobe metadata extraction + `is_browser_playable` derivation (`media/probe.py`)
- Content-addressed thumbnail + preview/detection frame extraction via FFmpeg
  (`media/thumbnail.py`, `media/frames.py`, `media/artifacts.py`)
- Content-hash identity, rescan upsert, move detection, and tombstone on
  missing files (`sources/rescan.py`)
- `SCAN_SOURCE → PROBE → THUMBNAIL → SAMPLE_FRAMES` pipeline handlers
  (`media/handlers.py`), wired into the worker entrypoint
- `/api/sources` router (sub-path-validated add, list, per-source scan trigger)
- End-to-end integration test: 2-clip folder scan → both videos `READY`,
  0 failed jobs, real FFmpeg

**Carry-forward — behaviour change for Plan 2:**
- `SAMPLE_FRAMES` currently sets `video.status = ready` (Plan 1 terminal stage).
  Plan 2 **must** change this to enqueue `DETECT_FACES` instead and move the
  `ready` transition to after face clustering.

**Carry-forward — perf debt for large libraries (Plan 2+):**
- `rescan.upsert_video` reads the full file (`content_hash` via xxhash64) on
  every rescan pass. Add a `quick_signature` (size + mtime) fast-path skip
  before re-hashing to avoid redundant full-file reads on unchanged files.
- `tombstone_missing` is an O(N) ORM loop over all non-deleted videos for the
  source. Replace with a single bulk `UPDATE … WHERE content_hash NOT IN (…)`
  statement.

**Carry-forward — quality nit:**
- `media/_ffmpeg()` is duplicated in `thumbnail.py` and `frames.py`. Extract a
  shared `media/ffmpeg.py` helper in a follow-up to eliminate the duplication.

### Agent B — faces

**Plan 2a delivered** (branch `framewise-faces`):
- `buffalo_l` model wrapper (RetinaFace detector + ArcFace embedder, CPU ONNX)
  with a process-singleton `get_model()` (`faces/model.py`)
- 5-landmark similarity alignment to 112×112 ArcFace template (`faces/align.py`)
- Quality gates — `det_score < 0.65 → LOW_DET`, min-bbox `< 50px → SMALL`,
  Laplacian variance `< 60 → BLURRY`, `|yaw| > 35° → BAD_POSE` — mapping
  `QualityFlag` values from Plan 0 (`faces/quality.py`)
- Per-frame pipeline `process_frame(img) -> [FaceResult]` composing detect →
  align → quality → embed; real-data sanity test: same-person ArcFace cosine
  0.76 vs different-person 0.03 (`faces/pipeline.py`)
- `DETECT_FACES` handler: for each `detection_frames` row, reads the
  content-addressed JPEG, runs `process_frame`, stores one `Face` row per
  detected face with packed float32[512] embedding + content-addressed crop
  (ArtifactKind.CROP); `cluster_id` / `person_id` remain NULL (`faces/handlers.py`)
- `SAMPLE_FRAMES` now sets `status=DETECTING` and enqueues `DETECT_FACES`
  (instead of going straight to `READY`); `DETECT_FACES` sets `status=READY`
  as Plan 2a's terminal (Plan 2b will enqueue `RECLUSTER` here instead)

**Plan 2b delivered** (branch `framewise-faces-cluster`):
- Online k-NN assignment (`assign_online`): new quality-passing faces assigned to
  nearest person medoid (cosine ≥ 0.50) at the end of DETECT_FACES (`faces/cluster.py`)
- Person medoids: L2-normalized mean of quality-passing faces per person (`faces/medoids.py`)
- Batch HDBSCAN recluster (`recluster`): unassigned quality-passing faces →
  provisional `Person` + `FaceCluster` rows (euclidean on L2-normalized vectors,
  `min_cluster_size=3`, `min_samples=None` [=min_cluster_size; spec said 1 but
  that single-linkage-chains outliers into false merges], `allow_single_cluster=True`);
  HDBSCAN noise left unassigned; `person_id` is authoritative and never reassigned
  by a later batch (churn-free) (`faces/cluster.py`)
- Real-data purity: 2 PD identities (A/B face fixtures) → 2 pure people with
  HDBSCAN `min_cluster_size=2` (`tests/test_faces_recluster_realdata.py`)
- `RECLUSTER` job handler: runs `recluster(s)` then flips any video still in
  CLUSTERING to READY — Plan-2b simplification (single serialized worker);
  Plan 2c will make this per-video-precise (`faces/handlers.py`)
- `DETECT_FACES` terminal changed: calls `assign_online`, sets `CLUSTERING`,
  enqueues `RECLUSTER` unconditionally (even 0 faces → recluster no-ops →
  CLUSTERING→READY still fires). Status flow now:
  `pending → thumbnailing → sampling → detecting → clustering → ready`

**Plan 2c delivered** (branch `framewise-faces-review`):
- Review operations: name / merge / eject / not-a-person / bulk-assign — all with
  server-backed undo log (`ActionLog`) and cluster versioning; faces locked on
  assign (`person_id` authoritative + `locked=True`); `ReviewError` raised on stale
  version (`cluster_superseded` substring) or missing resource (`not found` substring)
  (`faces/review.py`)
- Cannot-link-aware recluster: `recluster` now enforces `CANNOT` constraints
  (from eject ops) by splitting any cluster that contains a constraint pair into
  separate persons; also skips `Face.ignored=True` faces entirely
  (`faces/cluster.py`)
- `/api/clusters/review` — cursor-paginated list of unreviewed clusters ordered by
  size desc; POST `/clusters/{cid}/name`, `/clusters/merge`, `/clusters/{cid}/eject`,
  `/clusters/{cid}/not-a-person`, `/clusters/bulk-assign`, `/actions/undo`;
  `ReviewError` with `cluster_superseded` → 409; `not found` → 404; other → 400;
  OverflowError/ValueError guards on int path params (mirror Plan 1 pattern)
  (`api/routers/faces.py`)
- `/api/people` — people with non-ignored faces, ordered by face count
  (`api/routers/people.py`)
- `/api/videos?people=&match=AND|OR` — AND uses `HAVING COUNT(DISTINCT person_id)==len(pids)`;
  OR matches any of the person IDs; card status via `CardStatus` + `preview_only`
  when ready+!playable (`api/routers/videos.py`)
- `openapi.json` + `frontend/src/lib/api/types.ts` regenerated and in sync;
  full suite 127 passed + 15 subtests; `tsc --noEmit` clean

**Remaining for later (deferred from Plan 2c scope):**
- Api-side centroid cache + "find similar faces/videos" (Plan 3 discovery)
- Per-library threshold self-tuning from user merge/split/undo history
- Per-video-precise `CLUSTERING→READY`: the Plan-2b RECLUSTER handler uses a
  blanket `UPDATE videos SET status=READY WHERE status=CLUSTERING` — safe only
  with a single serialized worker. Fix by threading `video_id` through RECLUSTER
  payload and updating only that video.
- `DBWriter` bulk-write path: bulk face-batch inserts (≤500 rows) should route
  through the DBWriter's bulk lane rather than the handler's direct `ctx["conn"]`.
- `recluster_job` has no per-video failure handling: if `recluster()` raises and
  exhausts retries, affected videos stay stuck in `CLUSTERING` (no `FAILED`).
  Fix together with per-video RECLUSTER (thread `video_id`, reuse `_video_txn`).
- `allow_single_cluster=True` false-merge zone: distinct identities with
  inter-group cosine >= ~0.82 (twins/very-similar relatives) can be pre-merged
  before review sees them. Calibration should test this boundary; the cannot-link
  /split review op is the correction path.
- Single-person noise: a real (non-looped) single-person clip with frame variation
  may leave some faces as HDBSCAN noise (`person_id=NULL`, needs_review). The
  bulk-assign review op should sweep them in.
- Calibration tension: `min_samples=None` favors fewer false merges but leaves
  more noise on varied single-person clips; `min_samples=1` is the opposite.
  Per-library self-tuning from user merge/split pairs should resolve this.
- The people filter (`/api/videos?people=&match=`) is the foundation for the
  Library people-filter UI (Plan 5).

### Agent C — discovery + player

**Plan 3 delivered** (branch `framewise-discovery-player`):
- `player/stream.py::resolve_video_path` — video id → on-disk path, confined to
  the boot-time source roots via the path-safety chokepoint (realpath + symlink
  guard); raises on missing/tombstoned/escaping paths.
- `GET /api/videos/{id}/stream` — Starlette `FileResponse`, native HTTP Range
  (200/206/Content-Range); 404 on missing/unsafe/deleted.
- `GET /api/artifacts/{kind}/{sha}` — content-addressed image serving; gated by
  `is_valid_sha` (64-hex) + `ArtifactKind` enum (no traversal possible).
- `POST /api/videos/{id}/watch` — upserts ONE WatchHistory row/video
  (`UNIQUE(video_id)` + IntegrityError-retry; refreshes `watched_at`).
- `discovery/rows.py` — SQL builders `recently_added`, `unwatched`,
  `on_this_day`, `same_folder`, `with_same_people` (all filter
  deleted=False + status=ready); `feed()` assembles the no-anchor rows and
  self-hides empty ones.
- `GET /api/discovery/feed` — `{rows:[{key,title,videos:[card]}]}`.
- `GET /api/videos/{id}` — detail: metadata + `people` (id/name/cover_face_id,
  deduped, ignored-excluded) + `same_folder` (ids) + `similar` (ids) +
  `watch_position_s`; 404 on missing/deleted.

**Carry-forward / deferred (Plan 4+ frontend + later):**
- "Similar" == shares-the-most-people (pure SQL). Embedding-based "find similar
  faces/videos" (the api-side centroid cache, deferred from Plan 2c) is still
  not built — add when a real similarity surface is needed.
- The home `feed()` only uses the **no-anchor** rows (recently added / on this
  day / unwatched). The anchor rows (same-folder, same-people, similar) are
  exposed via the **video-detail** endpoint, not the feed. "Continue watching"
  and "Long forgotten" rows are not built.
- `/people/{id}/videos` is not added (the Library people-filter on `/videos`
  covers per-person browsing; add a dedicated route if the People screen needs
  it).
- **Card-shaping duplication (minor DRY):** `discovery._card()` duplicates the
  card status/shape logic in `videos.list_videos`. If a third consumer appears,
  extract a shared `video_card(v)` helper.
- **Detail `status` is the RAW pipeline status** (`v.status`, e.g. "ready"),
  not the `CardStatus` the list/feed cards use — deliberate (detail exposes
  pipeline state); the FE detail screen should pair it with `playable`.
- The card-status **counts** endpoint (decision #1) is still NOT built — add it
  with `/videos` or here when the Library status filter UI (Plan 5) needs it.

**Final-review resolutions (applied in Plan 3, for Plan 4 awareness):**
- `GET /api/videos?ids=1,2,3` batch filter ADDED — the detail endpoint's
  `same_folder`/`similar` id arrays are directly fetchable (one call, shared
  card shape), so the Detail/Player screen does NOT need N+1 per-id calls.
- `GET /api/videos` now clamps person/id params to the signed-64 range before
  binding (an oversized id like `2**63` used to 500 at retired embedded database bind time and made
  the schemathesis contract gate seed-flaky; now robustly green).
- `POST /api/videos/{id}/watch` now 404s on tombstoned videos (symmetry with
  stream/detail).
- **Discovery feed is `limit`-capped (24/row), NOT cursor-paginated** — the spec
  mentioned `/discovery/feed?cursor=`; a thin feed of bounded rows doesn't need
  it. Plan 4 should not expect a feed cursor (the `/videos` list IS cursored).

### Agents D + E — frontend

**Plan 4 (frontend core) delivered** (branch `framewise-frontend-core`):
- Shell is now a **layout route** with `<Outlet/>` + active `NavLink`s; routes:
  `/` (Home feed), `/library`, `/library/:id` (detail+player), `/people` (Plan-5
  stub). `router.tsx` exports `routes` (array) + `router` + `AppRouter`.
- **Typed API layer** (`lib/api/client.ts`): `fetchFeed/fetchPeople/fetchVideo/
  fetchVideos/saveWatch` over the existing `apiGet/apiPost`; `qk.{feed,people,
  video,videos,videosByIds}` query keys; `lib/api/models.ts` interfaces;
  `lib/format.ts` (`artifactUrl/streamUrl/formatDuration`). MSW handlers cover
  all of it.
- **Components:** `VideoCard` (thumb via `/api/artifacts/thumbnails/{sha}`,
  duration, StatusChip, links to detail), `VirtualGrid` (row-virtualized; the
  all-rows fallback is **test-mode-only** — callers MUST wrap it in a
  fixed-height box, Library uses `70vh`), `PeopleFilter` (chips + AND/OR toggle,
  `aria-pressed`), `Player`, `EmptyState`.
- **Home** = discovery feed (rows of cards, loading/empty/error states).
- **Library** = grid + **URL-synced** people AND/OR filter (`?people=&match=`,
  deep-linkable) + cursor "Load more".
- **Video Detail** = `<video>` Range player (resume from `watch_position_s`,
  throttled `saveWatch` every ≥5s + on pause + `completed:true` on ended, and
  it no longer un-completes on unmount-after-ended) + metadata + people chips
  (→ `/library?people=ID`) + related strips (same_folder/similar via
  `/videos?ids=`).
- **Dev proxy** (`vite.config.ts`): `npm run dev` (:5173) → backend (:8000),
  `changeOrigin` + strip Origin so dev POSTs pass the host/origin guard.

**Carry-forward for Plan 5/6:**
- **"Load more" REPLACES the page** (doesn't append) — switch to
  `useInfiniteQuery` for true infinite scroll.
- **`VirtualGrid` uses fixed `columns={4}`** — make responsive (ResizeObserver)
  in polish.
- **shadcn/ui still not installed** (Tailwind v3 + tokens only). Agent E needs it
  for the Face Review type-ahead Combobox.
- **Jobs drawer is still the skeleton** — wire it to live `/jobs/summary`
  (2–5s poll, jobs-summary only — never the keyboard loop). The old 1s
  `Home.tsx` demo is gone (Home is the feed now).
- **`queryKeys.jobsSummary`** (old) coexists with the new `qk.*`; consolidate.
- People screen, **Face Review UI**, Settings/Sources → Plan 5.
- Golden-path Playwright **e2e** (real backend + seeded data) → Plan 6;
  current FE tests are component/integration with MSW.
- **`npm run lint` is red (3 errors, pre-existing structural)** — NOT in the DoD
  gate (`make phase0` runs vitest, not eslint). Errors are
  `react-refresh/only-export-components` on `router.tsx` (exports `routes`/`router`
  config beside `AppRouter`) and `JobsDrawer.tsx` (exports a hook beside
  components). Fix by splitting config/hooks into their own files when convenient.
  Also: no `<video>` caption track (jsx-a11y, not configured) and no `jsx-a11y`
  eslint plugin — add a11y linting + captions affordance in Plan 6 polish.

**Plan 5a delivered** (branch `framewise-people-sources`):
- **Backend additions:** `GET /api/clusters/{cid}/faces` (crops, best-first,
  paged); `GET /api/clusters/review` items now carry `sample_crops` (medoids
  first); `GET /api/people` items now carry `cover_crop_sha` (resolved from
  `cover_face_id`); `POST /api/people/{id}/rename`.
- **People screen** (`/people`, real — stub gone): crop avatars, face counts,
  inline rename, card/name links to `/library?people=ID`.
- **Settings/Sources** (`/settings` + nav): list sources, add by sub_path+label,
  per-source Scan; surfaces add errors.
- **JobsIndicator** in the header: live 3s poll of `/jobs/summary`, shows
  "N processing" / "idle" (+ failed count). Replaces the skeleton-drawer TODO
  for a status surface (the `JobsDrawerProvider/Slot` is still present/unused).
- FE API layer + MSW for review queue / cluster faces / rename / sources.

**Carry-forward to Plan 5b (Face Review UI) + later:**
- **Face Review UI is Plan 5b** — consumes `/clusters/review` (queue) +
  `/clusters/{cid}/faces` (grid/eject) + the Plan-2c action endpoints
  (`name`/`merge`/`eject`/`not-a-person`/`bulk-assign`) + `/actions/undo`. The
  naming type-ahead is a lightweight Combobox (no shadcn/ui).
- **`409 cluster_superseded`** is still `{code,message}` only (can't embed the
  fresh cluster) — 5b handles it by refetching the queue + toasting "moved on".
- Person-level **merge/delete** not built (cluster-level merge is in 5b).
- JobsIndicator is totals-only (`/jobs/summary` returns no per-job list);
  unused `JobsDrawerProvider/Slot` can be removed or repurposed for a details
  popover later.

**Plan 5b delivered** (branch `framewise-face-review`) — the 5-screen MVP is complete:
- **Face Review screen** (`/review`): head-of-queue cluster, selectable `FaceGrid`,
  `NameCombobox` (existing person → `person_id`, novel name → create), **Not a
  person**, **Remove selected** (eject), server-token **Undo** toast, and
  `409 cluster_superseded` → reload queue + non-undo toast. All inputs disable
  while any mutation (incl. undo) is in flight.
- **`ApiError`** (code/status) added to the API client — both `apiGet`/`apiPost`
  throw it; the Review screen special-cases `code === "cluster_superseded"`.
- Components: `NameCombobox` (lightweight a11y combobox, no shadcn — options use
  `onMouseDown` to beat input blur), `FaceGrid` (aria-pressed crop toggles),
  `Toast` (message + optional Undo).
- **Design choice (no separate Merge UI):** identity is person-centric, so naming
  two clusters with the same existing person groups them. The Plan-2c
  `merge_clusters`/`bulk_assign` endpoints remain available for a future
  "select multiple groups" affordance.

**Carry-forward (Plan 6 polish):**
- Combobox keyboard arrow-nav + `aria-activedescendant` is basic (click/Enter only).
- Toast has manual-dismiss only (no auto-dismiss timer); a single toast (no stack).
- Eject-all-faces edge leaves an empty unreviewed cluster (cosmetic).
- Review screen is not yet in the golden-path e2e (Plan 6).
- `409` envelope still can't embed the fresh cluster (`{code,message}` only) — the
  reload-on-conflict UX makes this acceptable for the MVP.

### Agent E + integration — the `409` conflict envelope needs extension
- The re-cluster-under-the-user contract returns
  `409 {error:'cluster_superseded', current:Cluster}`. The current `error()`
  envelope is only `{code, message}` — it cannot embed `current`. Extend the
  envelope (e.g. an optional `details` field) before Agent E's cluster actions.

### DevOps / integration
- **Docker SPA path is pinned to `python3.12`** (`app.py` `parents[3]` resolves
  to `/usr/local/lib/python3.12` and the Dockerfile copies `dist` there). Add a
  `FRAMEWISE_STATIC_DIR` env override before bumping the base image.
- **No worker healthcheck / resource limits** in compose (api has a
  healthcheck). Add an exec-based worker healthcheck + `mem_limit`/`cpus`.
- **`ALLOWED_HOSTS` is hardcoded** `{127.0.0.1, localhost}` — document the
  reverse-proxy requirement (proxy must present `Host: localhost`) or make it
  configurable when LAN exposure is built.
- **Migrations-on-start:** containers do not run `alembic upgrade head` on boot
  (Plan-0 smoke only hits `/api/health`, which needs no tables). Add a
  migrate-on-start entrypoint before real ingest.

---

## Plan 6 delivered (branch `framewise-hardening`) — integration & hardening
- **Golden-path backend integration test** (`backend/tests/test_golden_path.py`):
  loops PD fixture faces into clips → in-process worker scan/probe/sample/detect/
  embed/cluster → name a cluster via the real API → the person filters the library
  to exactly their videos → 206 stream. The capstone E2E proof, in the suite.
- **Seeded Playwright UI golden path** (`make golden` → `scripts/run_golden_path.sh`
  + `scripts/seed_golden.py` + `frontend/e2e/golden_path.spec.ts`): Review → name →
  People → filter Library → play. NOT in `phase0` (heavier; run on demand).
- **Deploy:** migrate-on-start `docker/entrypoint.sh` (alembic upgrade head → exec);
  `FRAMEWISE_STATIC_DIR` override; worker healthcheck + `mem_limit`/`cpus` on both
  services.
- **FE polish:** responsive `VirtualGrid` columns (ResizeObserver + `minColWidth`);
  Library **infinite scroll** (`useInfiniteQuery`, appends); lint cleanup — route
  config split to `app/routes.tsx`, `AppRouter` removed (main renders
  `RouterProvider`), unused `JobsDrawer` deleted, `queryKeys`→`qk.jobsSummary`,
  ternary-statement toggles replaced. **`npx eslint .` is now 0 errors** (was red
  since Plan 0). Toast auto-dismiss (6s).
- **Bugs the e2e caught + fixed:** (1) **SPA history fallback** — `SPAStaticFiles`
  serves `index.html` on 404 so deep routes (`/review`, `/library/5`) survive a
  refresh/bookmark; unknown `/api/*` still 404s JSON. (2) Review actions now
  invalidate `qk.people` so a freshly-named person appears immediately.

**Remaining / explicit non-goals (post-MVP):**
- **Optional password auth NOT built** (config has `password_hash`, but no auth
  middleware) — implement before ANY non-localhost exposure. (User-deselected for
  Plan 6.)
- Worker healthcheck is shallow (DB-file existence, not a heartbeat row).
- `409` envelope still `{code,message}` (reload-on-conflict UX makes it acceptable).
- The combobox keyboard arrow-nav / `aria-activedescendant` remains basic.

## Activity Monitor delivered (branch `framewise-activity-monitor`, post-MVP)
- **`JobLog` table** (+ migration `d4e5f6a7b8c9`, down_rev `c1d2e3f4a5b6`): append-only
  worker telemetry; `id` is the stream cursor.
- **`framewise/jobs/logs.py`**: `log_event(conn,...)` (INSERT+commit, swallows
  exceptions — never breaks a job; worker is the single writer) +
  `build_activity_snapshot(session, after_log_id)` → `{totals,running,recent,logs,last_log_id}`.
- **Worker** `run_once` logs each job lifecycle (started / done+duration / failed+error)
  and passes `ctx={conn,job_id,video_id}`; `scan_source` logs "discovered N videos",
  `detect_faces` logs "detected N faces".
- **Endpoints**: `GET /api/activity?after_id=` (snapshot), `GET /api/jobs`
  (running/recent/totals), `GET /api/jobs/logs?after_id=` (cursor), SSE
  `GET /api/activity/stream` (`include_in_schema=False`; first frame before first sleep;
  `run_in_threadpool` snapshot; breaks on disconnect).
- **Frontend**: `useActivityStream` (EventSource + 2s polling fallback, 500-line ring
  buffer) + `/activity` screen (now-processing, recent, live raw-log tail).
- Also fixed `queue.fail()` to stamp `finished_at` on terminal failure (recent-list order).

**Carry-forward (Activity):** JobLog is unbounded (add retention/prune); SSE polls the
DB per-client each 1s; only lifecycle + 2 handler lines captured (no ffmpeg stderr
streaming); SSE→polling fallback + "polling" badge untested; `make_session_factory`
rebuilt per SSE tick (cache it); `qkActivity` unused.

## User-requested features — DELIVERED
- **Threshold clustering** (`faces/cluster.py::_greedy_threshold_labels`, `CLUSTER_COS=0.50`):
  replaced HDBSCAN (which over-merged distinct people into one garbage cluster) with
  greedy centroid-threshold grouping → coherent per-person clusters; validated on
  real CC-BY video (Tears of Steel) → 7 clusters, cohesion 0.76–0.95, cross-video.
- **Face thumbnails under the player**: detail endpoint people carry `cover_crop_sha`;
  `VideoDetail` renders circular face cards.
- **Delete / Rescan source** (`sources/service.py::purge_source`,
  `DELETE /api/sources/{id}`, `POST /api/sources/{id}/rescan`, Settings buttons):
  cross-source-safe cascade purge of a source's videos/frames/faces/watch/jobs +
  orphaned people/clusters + content-addressed artifact files (unlinked only when no
  surviving row references the sha); **never touches the source files on disk**.
  Carry-forward: purge during active processing lets in-flight worker jobs fail
  gracefully; queued-but-not-yet-created scan/probe jobs aren't purged; hard purge,
  no undo (confirm-gated in the UI).

## Frozen artifacts the module plans build against
- DB schema + models: `backend/framewise/db/models.py` (+ Alembic baseline).
- Contracts: `backend/framewise/contracts/` (enums, payloads, embeddings,
  identity, playable, paths, pathsafety, envelope).
- Job queue/worker: `backend/framewise/jobs/`, `backend/framewise/worker/`.
- API + OpenAPI: `backend/framewise/api/`, `openapi.json` (root).
- FE foundation: `frontend/src/{lib,components,app,mocks}`.
- Fixtures: `fixtures/` · DoD gate: `make phase0` · DoD checklist: `phase-0-DoD.md`.
