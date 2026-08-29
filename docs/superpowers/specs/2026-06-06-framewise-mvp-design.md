# Framewise — MVP Design Spec

**Status:** Approved design (pending final user review) · **Date:** 2026-06-06

> Framewise is a local-first, dark-mode video library that scans your local and NAS videos, detects people privately on-device, and helps you rediscover videos through smart suggestions, face search, and fast playback.

This spec was developed through a brainstorming session and **two rounds of multi-agent senior-persona review** (Software Architect, ML Engineer, Backend/Data Engineer, Frontend/Product, Security/DevOps, and QA/Delivery). Their must-fix findings are folded into the decisions below.

---

## 1. Goals & Non-Goals

### Goal of this build
Ship a working MVP that exercises **all four subsystems** — media/scan, background jobs, on-device ML face pipeline, and the web app — with clean module boundaries so independent agents can build pieces in parallel. The differentiator and "wow" is **private, face-aware video discovery**: scan → faces cluster → user names "Mom"/"Rahul" → filter/rediscover videos by person.

### In scope (MVP)
- Add local + SMB/NAS source folders (as mounted volumes); scan & index.
- FFprobe metadata, thumbnails, preview frames.
- Web-based player for browser-native codecs; graceful "Preview only" fallback otherwise.
- retired embedded database-backed background job queue with visible processing states.
- On-device face detection → alignment → embedding → clustering.
- Manual person naming, merge/split/eject, filter videos by person (AND/OR).
- Thin discovery feed (cheap rows only).
- Dark-mode-only web UI: 5 core screens at full polish.
- Self-hosted via Docker; localhost-default with optional single password.

### Non-goals (explicitly deferred)
Full transcoding · mobile apps · cloud sync · multi-user/RBAC · advanced recommendations · audio transcription · scene/object recognition · semantic/text search · public sharing · FAISS/vector-DB · GPU inference · 2-stage clustering (revisit only if Phase-2 profiling demands).

---

## 2. Locked Decisions

| Decision | Choice |
|---|---|
| Build scope | All four subsystems, architected for parallel subagent development |
| Deployment | Self-hosted Docker; **one image, two commands** (api / worker). FastAPI also serves the built React SPA as static files (same origin, no CORS). Browser access over LAN. |
| Sources | Read-only mounted volumes (local + SMB/NAS = paths). Separate **writable data volume** for retired embedded database DB + thumbnails + preview frames + face crops. **DB lives on local data volume only — never on SMB.** |
| Server stack | All-Python: FastAPI API + Python background worker sharing SQLAlchemy/Pydantic models. |
| Frontend | React + Vite SPA, dark-mode only. Tailwind + shadcn/ui + TanStack Query. Native HTML5 `<video>`. |
| Architecture | Modular monolith with strong internal module boundaries. |
| ML | CPU via ONNX Runtime; InsightFace `buffalo_l` (RetinaFace detector + ArcFace 512-d embeddings); models **baked into the image**. |
| Playback | Native codecs (H.264/AAC MP4, WebM) play directly; others show thumbnail + metadata + people with a first-class "Preview only — transcoding later" badge. No transcoding. Scan/faces/discovery work for **all** videos regardless of playability. |
| Auth | Bind `127.0.0.1` by default; optional single shared password (env → argon2 hash, session cookie); reverse-proxy + TLS documented for exposure. No multi-user. |
| UI scope | 5 core screens (Library, People, Face Review, Video Detail, Player) + thin self-hiding Home + Settings. Jobs = top-bar progress drawer (not a screen). Sources = section in Settings. |
| Discovery | Thin: cheap SQL rows only, self-hiding when empty. |
| Test fixtures | Synthetic generated faces/clips (reproducible, no licensing/privacy issues). |

---

## 3. Architecture

A single Python codebase (modular monolith) packaged into **one Docker image** with two entrypoint commands:
- **`api`** — FastAPI: REST endpoints + serves the built SPA static bundle. Does only tiny, infrequent writes (see §5).
- **`worker`** — background job processor: media + ML pipeline. Owns the heavy writes.

```
Browser SPA ─HTTP─► FastAPI (api)  ─► retired embedded database (metadata + jobs + embeddings)
                         ▲                    ▲
                         │ centroids cache    │ job table (poll/claim)
                         │                    ▼
                   read-only video      Worker (single-writer thread + ML lanes)
                   mounts (local/SMB)   ─► FFmpeg/FFprobe ─► ONNX/InsightFace
                   data volume          ─► thumbnails · preview frames · face crops
```

**Internal modules** (each a clean public interface; an agent owns each):
`db/models` · `sources` · `media` · `jobs` · `faces` · `discovery` · `player` · `api` · `frontend`.

Boundary enforcement: modules depend only on `db/models` and the frozen shared helpers (§13); cross-module calls go through published interfaces, never internal functions.

---

## 4. Data Model (retired embedded database via SQLAlchemy)

Embeddings are stored as **L2-normalized** `float32[512]` blobs (cosine = dot product; re-normalize after any mean op). Crops/thumbnails/preview frames are **content-addressed files** on the data volume (`{kind}/{sha256}.jpg`), never DB blobs.

- **`sources`** — id, label, root_path (must resolve inside a boot-time allowlisted root), type(local/smb), last_scanned_at, status.
- **`videos`** — id, source_id, abs_path *(mutable)*, **content_hash** *(xxhash64 of full file = stable identity)*, filename, container, video_codec, audio_codec, duration, width, height, fps, size, fs_created, fs_modified, thumbnail_sha, playable(bool), **pipeline_version**, status(`pending→probing→thumbnailing→sampling→detecting→clustering→ready` / `failed`), error, deleted(tombstone bool), added_at.
- **`preview_frames`** — id, video_id, ts_seconds, image_sha. *(UI hover-scrub only; decoupled from detection frames.)*
- **`detection_frames`** — id, video_id, ts_seconds, image_sha. *(Sampled for face detection; the media→faces seam.)*
- **`faces`** — id, video_id, frame_id, bbox, det_score, crop_sha, **embedding** (L2-norm float32[512] blob), **quality_flags** (bitset), aligned(bool), **cluster_id** *(ephemeral)*, **person_id** *(authoritative identity)*, **locked** *(bool — human-assigned, never overwritten)*.
- **`face_clusters`** — id, **ephemeral** (recomputed each batch), centroid, medoid_face_ids, size, status(unreviewed/named/ignored), revision/version, superseded_by.
- **`people`** — id, name, cover_face_id, created_at.
- **`face_constraints`** — id, face_a, face_b, type(`MUST`/`CANNOT`). *(From user merge / "not the same person".)*
- **`jobs`** — id, type, payload(Pydantic-typed JSON as TEXT), status(queued/running/done/failed), priority, attempts, max_attempts, worker_id, **lease_until**, **lease_epoch** *(fence)*, error, created_at, started_at, finished_at.
- **`watch_history`** — id, video_id, position_s, completed, watched_at.
- **`cache_version`** — single row counter, bumped inside any cluster-mutating write txn (drives centroid-cache refresh).

**Indexes:** `jobs(status, priority)`; `faces(video_id)`, `faces(cluster_id)`, **`faces(person_id, video_id)`** *(composite — powers the AND/OR people filter)*; `videos(source_id, status)`, `videos(content_hash)`, `videos(deleted)`.

All timestamps stored UTC (ISO-8601 TEXT or epoch INTEGER). Migrations via **Alembic** from day one (`render_as_batch=True`; run with worker stopped).

---

## 5. Concurrency & Job Queue

**Single-writer mechanism (mandated):** within the worker, **one dedicated writer thread** owns the only write-mode connection. Decode/detect/embed run on other threads but are **read-only** (`PRAGMA query_only=ON`); they produce result batches and `put()` them onto a **two-lane in-process queue**:
- **Control lane** (job claim, heartbeat/lease renew, status updates) — drained first, always.
- **Bulk lane** (face/frame insert batches ≤ 500 rows/txn) — drained between control ops so long batches never stall the queue.

**API as sanctioned second writer:** the api process is separate and cannot share the in-process queue. Its writes are tiny and rare (create job, name person, mark watched), so it writes **directly** under WAL + `busy_timeout`. This is the *one* documented exception to single-writer; everything heavy goes through the worker's writer thread.

**Connection pragmas (every connection):** `journal_mode=WAL`, `busy_timeout=5000`, `synchronous=NORMAL`, `foreign_keys=ON`. Connection-per-thread (retired embedded database connections aren't shareable). DB + `-wal`/`-shm` on the local data volume only.

**Job claim (atomic, single statement under the write lock; retired embedded database ≥ 3.35):**
```sql
UPDATE jobs SET status='running', worker_id=?, lease_until=?, lease_epoch=lease_epoch+1
WHERE id = (SELECT id FROM jobs
            WHERE status='queued' AND attempts < max_attempts
            ORDER BY priority, id LIMIT 1)
RETURNING *;
```
**Lease/fence + reclaim:** heartbeat interval 10 s, lease 60–90 s (5–10× heartbeat). **Orphan reclaim runs on worker start** (crash-restart case): `status='running' AND lease_until < now → status='queued', attempts+1`. Every claim bumps `lease_epoch`; a stale worker's late write is fenced (`WHERE worker_id=? AND lease_epoch=?` loses). *(No periodic heartbeat sweep in MVP — single worker, reclaim-on-start suffices.)*

**Idempotency:** all writes are upserts keyed on natural keys (`(video_id, frame_id, det_index)` for faces, etc.) so re-runs and the rare double-claim window are safe.

**Priority:** metadata/thumbnail jobs outrank face jobs → library is browsable fast while faces churn.

**Pipeline (per video; `video.status` mirrors stage):**
`SCAN_SOURCE → PROBE → THUMBNAIL → SAMPLE_FRAMES → DETECT_FACES → ALIGN+EMBED_FACES → ASSIGN(online) → READY`. A debounced **batch `RECLUSTER`** job runs separately. Playback unlocks after PROBE+THUMBNAIL; face stages never block browse/playback; any face-stage failure degrades gracefully.

---

## 6. Media Pipeline (`media` + `sources`)

- **`sources`**: validate a source path resolves inside a boot-time allowlisted root (§11); walk the tree; compute **content_hash** (xxhash64 over full file; size+mtime kept only as a fast-path skip heuristic, never as identity); detect moved/renamed (same hash, new path → update `abs_path`) and deleted (missing → tombstone, keep face/person data) on rescan.
- **`media` (pure functions over paths)**: `probe(path)` (ffprobe → metadata), `make_thumbnail(path, ts)`, `sample_preview_frames(path, n≈15)` (low-res, even spacing, UI only), `sample_detection_frames(path)`.
- **Detection-frame sampling is a single ffmpeg pass** combining scene-cut detection and a frame-rate cap to avoid double-decoding:
  `select='gt(scene,0.3)+not(mod(n,N))'`, capped at **~1 frame / 2 s**, at **720p**, with a min-face-size gate applied downstream. Detection frames are persisted (re-runnable) as content-addressed files.
- **`is_browser_playable(container, vcodec, acodec)`** is a single shared pure-function authority (frozen contract) used by both `player` and the API; the frontend never reimplements it.

---

## 7. ML Face Pipeline (`faces`)

**Identity belongs to the face, not the cluster.** `person_id` lives on each face and is the stable key; `face_clusters` are disposable (HDBSCAN relabels every run, so identity is never keyed off `cluster_id`). This single decision eliminates re-cluster churn *and* the "groups change under the user" UX problem.

**Per-face processing:**
1. **Detect** (RetinaFace) → bbox + 5 landmarks + det_score.
2. **Align** — similarity transform via the 5 landmarks to **112×112** *before* embedding. (Non-negotiable; biggest quality lever.)
3. **Quality gate** (to seed/represent a cluster): det_score ≥ 0.65 · min bbox short side ~50 px (raise ~70 px at 1080p) · blur var-of-Laplacian computed **on the aligned 112×112 crop** · |yaw| ≤ 35°. Low-quality faces may still be *assigned* but never seed/represent. Stored in `quality_flags`; rejections logged for recalibration.
4. **Embed** (ArcFace) → L2-normalized `float32[512]`.

**Clustering — two paths, one source of truth:**
- **Online (instant, "show something now"):** greedy k-NN of each new quality-passing face to existing **person medoids**; assign if cosine ≥ **0.50** (tentative, `locked=false`), else unassigned.
- **Batch `RECLUSTER` (source of truth; debounced ~60 s after ingest, or manual):**
  1. Partition faces into **locked** (human-assigned) and **free**.
  2. Collapse each `MUST` group to one super-point (mean, re-normalized).
  3. **HDBSCAN** (`min_cluster_size=3`, `min_samples=1`, `cluster_selection_method='eom'`, **euclidean on L2-normalized vectors** — monotonic with cosine, avoids HDBSCAN's slow cosine path) over free + super-points.
  4. A cluster containing ≥1 locked face → its free faces **inherit that person_id** (tentative). A cluster spanning two locked person_ids → do **not** merge; split by nearest medoid.
  5. Enforce `CANNOT` as a **post-process split** (HDBSCAN isn't natively constrained); cannot-link always wins over any proposed merge.
  6. HDBSCAN **noise (−1) → `needs_review`, never dropped.**
  - **Invariant:** a `locked` face is never relabeled by batch. Naming a person between batches is always safe.

**Calibration (made actionable):** ship fixed defaults — cluster/merge threshold **0.42** (split-favoring; a false split is human-correctable, a false merge silently mixes two people), online-assign **0.50**. An internal calibration script runs the public LFW/AgeDB set through *our exact* align→embed pipeline to confirm the FAR≈1e-3 operating point. Per-library self-tuning: accumulate user merge/split pairs as labels; once ≥ 50, nudge the per-library threshold to minimize constraint violations. All thresholds are config-overridable.

**Person medoids** (distinct from the per-cluster `face_clusters.medoid_face_ids` used inside a batch) are per-`person_id` representatives derived from each person's high-quality, preferably `locked` faces. They are what online assignment matches against and what the api uses for similarity/filtering. Before any person exists (first import, pre-batch), online assignment finds no match and leaves faces unassigned; the first batch creates provisional persons, after which online assignment can attach to them.

**Similarity ownership:** the **worker** holds full embeddings transiently (mmap, during clustering only). The **api** holds only **person medoids/centroids** (thousands of vectors, a few MB) for query-time cosine — it never loads the ~2 GB of embeddings. Refresh via the `cache_version` counter + atomic file-rename swap.

*(2-stage per-video→global clustering is deferred; flat brute-force + mmap is fine to ~10⁵ faces. Revisit in the Phase-2 perf pass only if profiling demands.)*

---

## 8. Discovery (`discovery`) — thin

Cheap SQL rows only; each row self-hides when empty so Home grows as the library matures:
- **Available at ingest:** Recently added · Same folder · Unwatched · On-this-day (date metadata).
- **Once faces are named:** Videos with the same people · Similar (by shared people / same source).
- **Deferred:** Continue watching, Long forgotten, Random throwback, memories beyond on-this-day.

`similar(video_id)`, `same_people(video_id)`, `same_folder(video_id)`, `feed()` return cursor-paginated lists.

---

## 9. Player (`player`)

- `is_browser_playable(...)` authority (shared, §6).
- **Range streaming** via Starlette `FileResponse` (not hand-rolled) off a threadpool; correct 206/200/416/suffix handling. Served only through the **path-safety chokepoint** (§11).
- `watch_history` upserts (position, completed) drive Continue-watching later and per-card "watched" state.
- Non-playable videos are never routed to an erroring player; the detail page leads with people + metadata.

---

## 10. Security & Privacy

- **Path-safety chokepoint** (single function, every file-serving route — video/thumbnail/crop/preview): accept an **integer id only** → look up → for video files, canonicalize (`realpath`) and assert the result `is_relative_to` a **boot-time allowlisted root**, **reject symlinks** (`O_NOFOLLOW` + `fstat` regular-file check); for data-volume artifacts, serve by **content-addressed name** (`{kind}/[0-9a-f]{64}.jpg`) joined to a fixed dir — no DB/user path ever touches the filesystem join (removes the TOCTOU class). 404 on any violation; never reveal host paths.
- **Source roots = immutable policy, not data.** The allowlist is computed once at boot from an env var (`FRAMEWISE_SOURCE_ROOTS`, matching the `:ro` mounts). "Add source" in the UI is a **sub-path validator** (must resolve inside a boot root), never a root *registrar*. Serve-time checks compare against boot roots, so a tampered DB row can't widen the boundary.
- **Auth/network:** bind `127.0.0.1` by default; optional single shared password (env → argon2 hash → session cookie). Even password-less: enforce a **Host-header allowlist** (`localhost`/`127.0.0.1`) to block DNS-rebinding, require **`Origin`/`Sec-Fetch-Site: same-origin`** on all mutating routes, **deny CORS** by default. Cookies: `HttpOnly`, `SameSite=Strict`, `__Host-` + `Secure` under TLS. Exposure beyond localhost goes through a documented Caddy/nginx + TLS reverse proxy. Worker exposes **no** TCP/HTTP surface (exec-based healthcheck).
- **Privacy promise verified, not asserted:** models **baked into the image** (checksum-verified, no first-run download); all frontend assets self-hosted (no CDN fonts/scripts/analytics/Sentry); offline env flags (`HF_HUB_OFFLINE=1`, ORT telemetry off, etc.); **CI runs the full golden path under `--network none`** and asserts zero outbound packets (grep-for-URLs kept only as a cheap fast-fail).
- **Container hardening:** non-root fixed UID/GID with `PUID`/`PGID` (NAS perm matching; boot-time writability probe, fail fast; never chown source mounts); source mounts `:ro`; `cap-drop ALL`; `no-new-privileges`; read-only rootfs with **tmpfs** for `/tmp` + cache dirs (and `TMPDIR`/`ORT`/`MPLCONFIGDIR` pinned there); mem/cpu limits.
- **Untrusted media:** ffprobe/ffmpeg/OpenCV/ONNX run only in the worker, with timeouts, `-nostdin`, output-size caps; ffmpeg pinned + patched.
- **Resource/DoS-on-self:** bounded worker concurrency; **disk free-space guard** pauses thumbnail/crop generation under a threshold.
- **Biometric data at rest:** crops + embeddings on the data volume; **delete-person purges crops+embeddings + tombstones** (restore can't silently resurrect); doc warns against cloud-syncing the data volume; at-rest encryption documented as opt-in.

---

## 11. Frontend (5 screens)

**Stack:** React + Vite, Tailwind, shadcn/ui, TanStack Query, native HTML5 `<video>`, dark-mode only.

**Screens:** Library browser · People · **Face Review** (the centerpiece) · Video Detail · Player. Plus a thin self-hiding **Home** and **Settings** (Sources live here). **Background jobs = a top-bar progress drawer**, not a screen.

**Key UX contracts:**
- **Progressive reveal:** a card renders as soon as a thumbnail exists (not gated on `ready`); a per-card **status chip** shows the stage (`probing → detecting faces → ready`) from a frozen status enum; the global progress pill expands the jobs drawer.
- **Non-playable = first-class:** same large thumbnail + a "PREVIEW ONLY" badge (not error styling); never routes to an erroring player.
- **People filter:** multi-select chips + explicit **"Together (AND) / Any (OR)"** segmented control (a labeled `radiogroup`), default AND, live result counts, **filter state in the URL** (shareable, survives refresh).
- **Face Review:** keyboard-first, one cluster at a time, ordered by **size × confidence**; type-ahead name field (Radix/shadcn Combobox, proper `role=combobox`/`aria-activedescendant`) autocompleting existing people or "create new"; `Enter` = name & next, `S` skip, `N` not-a-person, `M` merge, `⌘Z` undo; shift-click to **eject outliers before naming**; long tail → **bulk-assign mode**.
- **Naming uses optimistic local mutation** (advance immediately; background mutation; invalidate *summary/counts*, never the active card). **Polling is for jobs/progress only** (TanStack `refetchInterval` 2–5 s, backed off when tab hidden) — it never drives the keyboard loop.
- **Re-cluster-under-the-user contract:** clusters carry `version` + `superseded_by`; the **active cluster is pinned** client-side for the interaction; the name action targets `{cluster_id, version}` and the label follows the **faces**, so regrouping can't lose it; a stale version → **`409` soft conflict** ("this group changed — N faces moved", Review / Apply-anyway), never silent loss; queue reorder is debounced to the next advance.
- **Undo is server-backed:** every face action returns `{undo_token, resulting_state}`; `⌘Z` calls a reversal endpoint (client-only undo would desync after a re-cluster).
- **Virtualization** (`@tanstack/virtual`) for the 30k-video grid and the thousands-of-clusters queue — a Phase-0 primitive, not retrofitted.
- **Empty/first-run states:** first launch routes to a Sources/onboarding CTA; Library/People/Face-Review each have explicit zero-states distinct from "still processing."

---

## 12. API Surface (frozen in Phase 0)

Uniform **response/error envelope** + **cursor pagination** across all list endpoints.

- `GET /jobs/summary` → `{ totals:{processing,ready,preview_only,failed}, jobs:[{id,type,state,progress,eta?}] }` (pill + drawer + global counts).
- `GET /videos?cursor=&search=&people=&match=AND|OR` → `{ items:[VideoCard], next_cursor }`; `VideoCard={id, thumb_url|null, status:enum(probing|detecting_faces|ready|preview_only), playable:bool, people:[id], duration}`.
- `GET /videos/:id` · `GET /videos/:id/stream` (Range) · `POST /videos/:id/watch {position_s,completed}`.
- `GET /people?cursor=` · `GET /people/:id` · `GET /people/:id/videos`.
- `GET /clusters/review?cursor=` → `{ items:[Cluster], next_cursor }`; `Cluster={cluster_id, version, size, confidence, sample_face_urls[], suggested_name?, superseded_by?}`.
- Face-review actions — all accept `{cluster_id, version}`, all return `{undo_token, resulting_state}`, all share a `409 {error:'cluster_superseded', current:Cluster}` conflict body:
  `POST /clusters/:id/name {name|person_id}` · `POST /clusters/:id/eject {face_ids[]}` · `POST /clusters/merge {cluster_ids[]}` · `POST /clusters/:id/skip` · `POST /clusters/:id/not-a-person` · `POST /clusters/bulk-assign {cluster_ids[], person_id}` · `POST /actions/undo {undo_token}`.
- `GET /sources` · `POST /sources {sub_path,label}` (sub-path validator) · `GET /discovery/feed?cursor=`.

---

## 13. Phase-0 Frozen Contracts (the seams every module crosses)

Nothing fans out until these are frozen, code-generated, and published. **Backend:**
1. DB schema + SQLAlchemy models + Alembic baseline (batch mode).
2. Status/state enums: `video.status`, `face_clusters.status`, card status; **face/cluster/person state machine + review-action transition table**.
3. Job-type registry + per-type **Pydantic payload** schemas.
4. Embedding **pack/unpack + L2-norm** helper.
5. **`is_browser_playable()`** authority.
6. **Content-hash identity** + rescan/tombstone rule.
7. **Path-safety chokepoint** + env-immutable root allowlist.
8. **File-path / content-address authority** (`thumb/crop/preview/detection-frame` path + URL↔id mapping).
9. **Jobs queue core**: single-writer thread + two-lane queue, claim SQL, lease/epoch, reclaim-on-start — with concurrency + SIGKILL-recovery tests.
10. **Detection-frame contract** (schema/ownership of the media→faces seam) + synthetic detection-frame fixtures.
11. **Response/error envelope + cursor pagination** convention.
12. **`GET /jobs/summary`** shape.
13. **People AND/OR filter** query contract (+ composite index).
14. **`quality_flags`** vocabulary.
15. App skeleton: FastAPI + worker loop + config + **multi-stage Dockerfile** (Node build → Python runtime) + SPA static mount (history fallback, cache headers) + docker-compose.
16. **Published OpenAPI contract** + a **Phase-0 walking-skeleton E2E** (enqueue job → worker writes → api returns → one Playwright assertion).

**Frontend foundation (one agent, merged before D/E fan out):** Vite+Tailwind+shadcn dark theme tokens · routing + URL-state helpers · TanStack Query client (defaults, tab-hidden backoff, query-key conventions) · **generated API client + TS types from OpenAPI** · app shell (top bar, progress pill, **jobs-drawer slot** behind a stable context interface) · **virtualization primitives** (`VirtualGrid`/`VirtualList`) · status chip/badge components · optimistic-mutation + undo-stack utility · mock server wired to the OpenAPI.

**Fixtures (one owner):** synthetic identities (≥ 3 identities × ≥ 3 clips each) + `labels.json`, plus sample `mp4`/`mkv`/non-playable `HEVC` clips.

---

## 14. Error Handling & Resilience

- Job failure → `jobs.error` + `video.status=failed` + visible "needs retry"; bounded retries with backoff; idempotent re-runs.
- Corrupt/unreadable media → mark that video failed with reason; **worker keeps going** (one bad file never stalls the library).
- Disk free-space guard pauses thumbnail/crop generation; bounded concurrency.
- Path-validation failure → 404 (don't confirm existence) + log.
- retired embedded database: WAL + busy_timeout + single-writer; backup = stop-worker + `retired embedded database3 .backup` (never `cp` a live WAL DB); maintenance via WAL checkpoint (no periodic VACUUM).
- Crash mid-job → orphan-reclaim-on-start + fencing epoch ensures no duplicate side effects.
- Any face-stage failure never blocks browse/playback.

---

## 15. Testing Strategy

**Per-module TDD against frozen interfaces:**
- `media` — fixture clips (5 s H.264 mp4, mkv, non-playable HEVC): ffprobe parse, thumbnails, single-pass detection-frame sampler.
- `jobs` — concurrent claimers assert **no double-claim**; retry/attempts; **SIGKILL mid-job → reclaim + idempotent completion** (real crash, not a hand-set row).
- `faces` — clustering *algebra* via synthetic embeddings (deterministic): threshold, must/cannot-link, locked-face preservation across batch. **Plus real-data tests** (synthetic embeddings alone are false confidence): (a) golden identity set (5–8 synthetic identities × ~10 images) through the **full decode→detect→align→embed** path asserting same-person cosine > 0.45 / cross-person < 0.30 with a clean gap; (b) **alignment regression** (aligned crop matches a checked-in reference); (c) **end-to-end cluster purity ≥ 0.9** with the shipped 0.42 threshold; (d) quality-gate sanity (blurry rejected, sharp passes, gate pass-rate > 70%).
- `sources` — walk, content-hash identity, rename/move/delete→tombstone, **path-safety (traversal + symlink rejection)**.
- `player` — `is_browser_playable()` truth table; Range 206/200/416/suffix; path-safety rejection.
- `discovery` — row builders over seeded fixtures; empty-row self-hide.
- `api` — FastAPI TestClient.
- `frontend` — Vitest/RTL for face-review keymap + filter AND/OR + progressive states.

**Cross-cutting (the real de-riskers):**
- **Walking skeleton** in Phase 0 (above) — continuous integration from day one.
- **Bidirectional contract tests** — schemathesis validates the implementation against the OpenAPI; FE consumer tests run against the same spec artifact (kills enum/serialization drift).
- **Privacy/egress** — golden path under `--network none` asserts zero outbound.
- **Queue load** — N readers + writer + api write-loop for 60 s → zero lost writes, no unhandled busy errors.
- **Real Playwright journey** — keyboard review over many faces (name, skip, merge, undo, re-filter) + actual play & seek of a clip.
- **Migrations** — migrate a *populated* old DB forward.
- **Golden-path E2E** — ingest fixture library → READY + clustered → name a cluster → filter returns the right videos.

---

## 16. Build Sequencing & Definition of Done

**Phase 0 — Foundation** (one/two agents; everything in §13). **Exit gate:** schema frozen + Alembic up/down on a seeded DB; OpenAPI published *and* contract-tested; queue concurrency + SIGKILL-recovery green; **walking-skeleton E2E green**; FE foundation merged; fixtures + `labels.json` delivered. *No fan-out until all green.*

**Phase 1 — Parallel modules** (against frozen interfaces + fixtures + contract tests):
- **Agent A** — `sources` + `media` (walk, content-hash, rescan/tombstone, ffprobe, thumbnails, single-pass detection-frame sampler).
- **Agent B** — `faces` (align, detect, quality-gate, embed, online k-NN assign, batch HDBSCAN + reconciliation, merge/split/eject, calibration script). Develops against synthetic detection-frame fixtures so it never waits on A.
- **Agent C** — `discovery` (thin rows) + `player` (playability, Range streaming, watch_history).
- **Agent D** — frontend core (Library, Video Detail, Player, filter).
- **Agent E** — frontend people (People, Face Review, Settings/Sources, jobs-drawer contents).
**Exit gate (per agent):** module tests green against the frozen interface **+** the slice passes a contract test against the published OpenAPI (not its own mock).

**Phase 2 — Integration & hardening:** wire routers → modules; golden-path E2E **under network-block**; real-data cluster-purity ≥ target; keyboard-review Playwright journey; queue-load + crash-recovery; perf pass (medoid similarity, indexes, mmap cache); security verification (egress, path-safety, non-root container with mounted volumes, disk-full guard). **Exit gate:** all of the above green.

**Predicted #1 risk:** integration debt detonating in Phase 2. Mitigation is structural and lives in Phase 0 — the walking skeleton, bidirectional contract tests, and real-face fixtures must exist *before* fan-out so integration is continuous, not big-bang.

---

## 17. Configuration & Deployment

- **`docker-compose.yml`**: the app image with two services (`api`, `worker`) sharing the code; read-only source mounts; a writable data volume; tmpfs for `/tmp` + caches; mem/cpu limits; exec-based healthchecks; non-root user.
- **Env/config:** `FRAMEWISE_SOURCE_ROOTS` (boot allowlist), worker concurrency, ML thresholds/sampling, optional password hash, bind address, `PUID`/`PGID`. Secrets via env/`.env` (gitignored) + a config file on the data volume; nothing secret baked into the image.
- **Models** baked into the image at build (checksum-verified).

### Shippable default config
```yaml
model: buffalo_l (RetinaFace + ArcFace), ONNX Runtime CPU
embedding: float32[512], L2-normalized (re-normalize after any mean)
cluster_match_threshold_cosine: 0.42      # cluster/merge (split-favoring)
online_assign_threshold_cosine: 0.50      # provisional + gated-face assignment
hdbscan: { min_cluster_size: 3, min_samples: 1, metric: euclidean, selection: eom }
quality_gates: { det_score_min: 0.65, min_bbox_short_px: 50, blur_var_laplacian_min: 60, yaw_abs_deg_max: 35 }
sampling: { detection_fps_cap: 0.5, scene_threshold: 0.3, single_ffmpeg_pass: true, detection_res: 720p }
preview_frames: 15                         # UI only, decoupled
batch_recluster: { trigger: debounce_60s_after_ingest, plus_manual: true }
queue: { heartbeat_s: 10, lease_s: 75, max_attempts: 3, face_batch_rows: 500 }
overrides: per-library; self-tune thresholds from >=50 user merge/split pairs
```

---

## 18. Open Items / Future
- 2-stage clustering and FAISS if libraries exceed ~10⁵ faces (Phase-2 perf pass decides).
- Transcoding, transcription, semantic search, object/scene detection, mobile, multi-user — all post-MVP per §1.
- Per-library threshold self-tuning is shipped as a hook; the tuning policy can be refined with real usage data.
