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
- **Bulk-write path:** the `DBWriter` (single-writer thread + two-lane queue)
  exists but is NOT yet wired into the worker loop — `run_once` hands handlers a
  direct `ctx["conn"]`. Bulk embedding/face inserts (≤500 rows) MUST route
  through the DBWriter's bulk lane, NOT `ctx["conn"]`, or they stall the control
  lane. Wire DBWriter into the worker as Agent B's first task and define the
  handler→writer contract.
- **`quality_flags` mapping is unspecified:** `QualityFlag` (LOW_DET/SMALL/
  BLURRY/BAD_POSE) exists, but the detection-result→flag thresholds/mapping are
  not contracted. Decide and document them.

### Agent C — discovery + player
- Player relies on `is_browser_playable` (single source — do not reimplement).
- The card-status counts endpoint (see decision #1) lives here or with the
  `/videos` list.

### Agents D + E — frontend
- **`VirtualGrid` is missing** (only `VirtualList` was delivered). Agent D needs
  a grid virtualizer for the 30k-video Library grid.
- **URL-state helpers missing:** router exists, but no `useSearchParams`
  wrapper for the filter (`?people=&match=`) / deep links. Agent D adds them.
- **shadcn/ui not installed** (only Tailwind v3 + custom tokens). Agent E needs
  it for the Face Review type-ahead Combobox (`role=combobox`/
  `aria-activedescendant`). Scaffold before Agent E.
- **`queryKeys` convention:** only `jobsSummary` exists in `lib/api/client.ts`.
  Agree a key naming scheme before adding `videos`/`people`/`clusters` keys.
- **Polling interval:** the walking-skeleton `Home.tsx` uses 1s; production
  rows should use the spec's 2–5s (and jobs-summary only — never the keyboard
  loop).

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

## Frozen artifacts the module plans build against
- DB schema + models: `backend/framewise/db/models.py` (+ Alembic baseline).
- Contracts: `backend/framewise/contracts/` (enums, payloads, embeddings,
  identity, playable, paths, pathsafety, envelope).
- Job queue/worker: `backend/framewise/jobs/`, `backend/framewise/worker/`.
- API + OpenAPI: `backend/framewise/api/`, `openapi.json` (root).
- FE foundation: `frontend/src/{lib,components,app,mocks}`.
- Fixtures: `fixtures/` · DoD gate: `make phase0` · DoD checklist: `phase-0-DoD.md`.
