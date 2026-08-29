# Source-Rebuild Redesign — Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.
>
> **This is a PORT, not greenfield.** The full implementation + tests already exist on `feat/rebuild-redesign`. For each task, the *source of truth for code* is that branch (`git show feat/rebuild-redesign:<path>`); the *work* is adapting it to master's current APIs and verifying. Do NOT re-derive code from scratch; port it, adapt the named deltas, and make the ported tests pass.

**Goal:** Land the source-rebuild redesign on `master` with zero data loss, by re-implementing it against master's current code on an isolated integration branch, validated by both test suites + a clone-of-live dry-run before a single final merge.

**Architecture:** Port the branch feature file-by-file onto `feat/rebuild-on-master` (off current `master`), adapting to master's rewritten scan pipeline. Phases are additive backend infra first (no behavior change), the user-facing switch last.

**Tech Stack:** FastAPI, SQLAlchemy + Alembic, pytest (backend); React + Vitest + MSW (frontend); Postgres (live) / retired embedded database (tests).

## Global Constraints

- **master + live data untouched until the final gated merge.** All code on `feat/rebuild-on-master`.
- **No merge to master unless BOTH:** full backend + frontend suites green AND the clone dry-run shows zero unintended data loss. Else STOP and report.
- Backend tests must NOT hit live PG — run from repo root or with `FRAMEWISE_DATABASE_URL` overridden to a scratch/retired embedded database DB (known `.env`-leak hazard).
- Every new Alembic migration: fresh unique revision id, chained on master's current head; upgrade+downgrade tested. No duplicate revision ids; `alembic heads` == 1 at the end.
- Source of code per task: `git show feat/rebuild-redesign:<path>`. Reference spec: `docs/superpowers/specs/2026-06-20-rebuild-redesign-design.md`.
- No AI attribution in commit messages.

## Master-side deltas the port must reconcile (the actual work)

- Scan is **path-based**: `upsert_video(s, src_id, path)` returns `(v, needs)`; tombstone keys on `abs_path` via `tombstone_missing(s, src_id, seen_abs_paths)`. (Branch was hash-based: returned `created`, tombstoned on `content_hash`.)
- Scan body enqueues `PROBE` **and** `HASH_VIDEO`; has availability + mass-tombstone guards; heartbeats via `q.renew_lease(conn, job_id)`.
- Settings UI is split into sub-routes: `frontend/src/app/settings/SourcesSettings.tsx` (the old monolithic `Settings.tsx` is gone).
- Alembic head on master is later than the branch's parent `a2b3c4d5e6f7`; branch migration revision `b1c2d3e4f5a6` collides with a master revision → must be renamed.
- `src.status` already exists on master; decide and document whether the op-state machine or `src.status` is the source of truth for "busy" (Task 4).

---

## Task 0: Integration branch + dry-run harness + baseline

**Files:** Create `scripts/dryrun_rebuild.sh` (clone-restore + count-assert harness).

- [ ] **Step 1:** From current master, create the branch: `git switch -c feat/rebuild-on-master master`.
- [ ] **Step 2:** Back up live DB: `pg_dump -U framewise -h localhost framewise > /tmp/framewise_live_$(date +%s).sql` (record path). Capture baseline counts: `psql ... -c "SELECT 'videos',count(*) FROM videos UNION ALL SELECT 'faces',count(*) FROM faces UNION ALL SELECT 'people',count(*) FROM people UNION ALL SELECT 'face_clusters',count(*) FROM face_clusters"` → save to `/tmp/baseline_counts.txt`.
- [ ] **Step 3:** Write `scripts/dryrun_rebuild.sh`: (a) drop+create scratch DB `framewise_dryrun`; (b) restore the snapshot into it; (c) point `FRAMEWISE_DATABASE_URL` at it; (d) `alembic upgrade head`; (e) record counts; (f) run a rebuild on one source via the worker/handler; (g) record counts again; (h) print a before/after diff table. (Used in Task 8 — written now so it exists.)
- [ ] **Step 4: Commit** `chore(rebuild): integration branch dry-run harness + baseline`.

## Task 1: `source_ops` state engine (additive)

**Files:**
- Create: `backend/framewise/sources/source_ops.py` (port verbatim — no master-changed deps)
- Create: migration `backend/framewise/alembic/versions/<fresh>_source_op_columns.py` (port content; set `revision` = fresh id, `down_revision` = **current master head**)
- Modify: `backend/framewise/db/models.py` (add `op_worker_id`/`op_lease_until`/`op_job_id` columns to `Source`)
- Test: port `tests/sources/test_source_ops_transitions.py`, `test_source_ops_cas.py`, `test_source_ops_reclaim.py`, `tests/test_models_source_ops_columns.py`

**Interfaces produced:** `source_ops.claim(s, source_id, SourceEvent, worker_id, job_id, lease_seconds) -> bool`, `release_to_idle(...)`, `current_op(s, source_id) -> (SourceState, op_job_id)`, `force_clear(s, source_id)`, `reclaim_stale(...)`; enums `SourceState`, `SourceEvent`.

- [ ] **Step 1:** Port `source_ops.py` and the model columns: `git show feat/rebuild-redesign:backend/framewise/sources/source_ops.py` → write to target; add the 3 columns to `Source` in `models.py` matching the branch.
- [ ] **Step 2:** Create the migration: copy the branch's source-op-columns migration body; set `revision` to a fresh id, `down_revision` to `alembic heads` of current master.
- [ ] **Step 3:** Port the tests (the 4 files above) verbatim.
- [ ] **Step 4: Run** (from repo root, scratch DB): `python -m pytest backend/tests/sources/test_source_ops_*.py backend/tests/test_models_source_ops_columns.py -q` → expect PASS; `alembic upgrade head && alembic downgrade -1` round-trips.
- [ ] **Step 5: Commit** `feat(sources): source_ops state engine (ported)`.

## Task 2: Set-based chunked purge (DATA-LOSS-CRITICAL)

**Files:**
- Create: `backend/framewise/sources/purge.py` (port + reconcile)
- Create: migration `<fresh>_sha_indexes.py` (port; fresh revision, chained after Task 1's migration)
- Modify: `backend/framewise/db/models.py` (sha-column indexes if defined there)
- Test: port `tests/sources/test_purge_chunked.py`, `test_purge_orphans.py`

**Interfaces produced:** `purge_source_derived(s, source_id)` (chunked, set-based, scoped to one source); `compute_orphan_shas(s) -> dict[kind,set[sha]]` (library-wide).

- [ ] **Step 1:** Port `purge.py` from the branch.
- [ ] **Step 2: Reconcile to master schema** — diff `git show feat/rebuild-redesign:backend/framewise/db/models.py` against master's `models.py`; adjust `purge_source_derived` for any table/column/FK differences master introduced (esp. anything the scan rewrite added). The purge must enumerate every derived-row table that references the source/its videos on *current* master.
- [ ] **Step 3:** Port the tests; ADD a test asserting a person/cluster whose faces span TWO sources survives purging one source, and that an artifact sha still referenced by a surviving row is NOT in the orphan set.
- [ ] **Step 4: Run** `python -m pytest backend/tests/sources/test_purge_*.py -q` → PASS. Migration round-trip green.
- [ ] **Step 5: Commit** `feat(sources): set-based chunked purge + sha indexes (ported, reconciled to master schema)`.

## Task 3: Deferred artifact-GC sweeper

**Files:** Create `backend/framewise/sources/artifact_gc.py`; Test: port `tests/sources/test_artifact_gc.py`.

- [ ] **Step 1:** Port `artifact_gc.py` (uses `compute_orphan_shas` + `contracts/paths.py` `artifact_path`). Verify `paths.py` kinds/signature match current master.
- [ ] **Step 2:** Port the tests.
- [ ] **Step 3: Run** `python -m pytest backend/tests/sources/test_artifact_gc.py -q` → PASS (asserts referenced files survive, only true orphans removed).
- [ ] **Step 4: Commit** `feat(sources): deferred artifact GC sweeper (ported)`.

## Task 4: Async rebuild orchestrator + scan fusion (CONCURRENCY-CRITICAL)

**Files:**
- Create: `backend/framewise/sources/rebuild_handler.py` (port + reconcile)
- Modify: `backend/framewise/media/handlers.py` (fuse scan handler), `framewise/contracts/enums.py` (+`REBUILD_SOURCE`), `framewise/contracts/payloads.py` (+`RebuildSourcePayload`), `framewise/worker/launcher.py` (register handler), `framewise/worker/loop.py` (pass `worker_id` in ctx if branch needs it)
- Test: port `tests/sources/test_rebuild_handler.py`, `test_source_op_serialization.py`, `tests/test_worker.py` deltas

- [ ] **Step 1:** Add `REBUILD_SOURCE` to `enums.py` + `RebuildSourcePayload` to `payloads.py` (port). Register `rebuild_handler` in `launcher.py`.
- [ ] **Step 2: Fuse `scan_source` in `media/handlers.py`** — wrap master's CURRENT scan body in a `_scan_body(s, source_id) -> int` helper (keep master's path-based upsert/`needs`, `PROBE`+`HASH_VIDEO`, guards, `renew_lease`, `abs_path` tombstone). Add the branch's `source_ops` wrapper (`current_op`; REBUILD_RESCANNING → run `_scan_body` without claim; busy → no-op; IDLE → claim SCANNING → run → release in a finally). Document the `src.status` vs op-state decision in a comment. Remove the redundant PG advisory lock (state engine supersedes it).
- [ ] **Step 3:** Port `rebuild_handler.py`; reconcile its calls to `_scan_body`/`purge_source_derived`/`source_ops` to the signatures above.
- [ ] **Step 4:** Port the tests; ensure a test proves scan/rebuild/delete on one source cannot run concurrently, and rebuild resumes after a simulated mid-run crash.
- [ ] **Step 5: Run** `python -m pytest backend/tests/sources/test_rebuild_handler.py backend/tests/sources/test_source_op_serialization.py backend/tests/test_worker.py -q` → PASS.
- [ ] **Step 6: Commit** `feat(sources): async rebuild orchestrator + scan fusion (ported, reconciled to master scan)`.

## Task 5: API endpoints

**Files:** Modify `backend/framewise/api/routers/sources.py` (async rebuild `202`+coalesce+typed-confirm, progress endpoint + `paused_reason`, `force-clear`); Test: port `tests/api/test_rebuild_async.py`, `test_rebuild_progress.py`, `test_force_clear.py`.

- [ ] **Step 1:** Port the new endpoints/handlers from the branch's `sources.py` onto master's current router (master already has the `add_source` auto-scan + delete; add rebuild-async/progress/force-clear alongside, using `source_ops` + `rebuild_handler`).
- [ ] **Step 2:** Port the API tests (adapt fixtures to master's router/test style).
- [ ] **Step 3: Run** `python -m pytest backend/tests/api/test_rebuild_*.py backend/tests/api/test_force_clear.py -q` → PASS.
- [ ] **Step 4: Commit** `feat(api): async rebuild + progress + force-clear endpoints (ported)`.

## Task 6: Frontend

**Files:** Modify `frontend/src/lib/api/client.ts` (+rebuild-async/progress fns), `frontend/src/lib/api/models.ts` (+`RebuildProgress`), `frontend/src/hooks/queries/sources.ts` (+async rebuild + progress hook), `frontend/src/app/settings/SourcesSettings.tsx` (typed-confirm + progress badge — onto master's sub-route layout); Test: port `frontend/src/hooks/queries/__tests__/rebuild.test.tsx`, `frontend/src/app/__tests__/Settings.rebuild.test.tsx` (retarget to `settings/SourcesSettings`).

- [ ] **Step 1:** Port the client fns + models + hook from the branch.
- [ ] **Step 2:** Apply the typed-confirm + progress-badge UI into master's `settings/SourcesSettings.tsx` (NOT the old `Settings.tsx`).
- [ ] **Step 3:** Port the tests, retargeted to the current component path.
- [ ] **Step 4: Run** `cd frontend && pnpm exec vitest run src/hooks/queries/__tests__/rebuild.test.tsx src/app/__tests__/*ebuild* && pnpm exec tsc -b && pnpm lint` → PASS/clean.
- [ ] **Step 5: Commit** `feat(web): async rebuild UI on settings sub-route (ported)`.

## Task 7: Migration chain finalize

- [ ] **Step 1: Run** `cd backend && alembic heads` → expect exactly ONE head; no "present more than once" warning. If not, fix `down_revision` chaining / rename the colliding revision id.
- [ ] **Step 2:** Fix order-dependent alembic tests (`tests/test_alembic_upgrade.py`): use revision-anchored downgrades, not positional `-1`, so each migration's round-trip is independent of chain position. Keep BOTH master's (`person_references`) and the ported (`source_op_columns`, `sha_indexes`) tests.
- [ ] **Step 3: Run** `python -m pytest backend/tests/test_alembic_upgrade.py -q` + a full `alembic upgrade head && alembic downgrade base && alembic upgrade head` round-trip on a scratch retired embedded database DB → PASS.
- [ ] **Step 4: Commit** `fix(alembic): single linear chain + revision-anchored round-trip tests`.

## Task 8: Validation gate (MANDATORY before merge)

- [ ] **Step 1: Full backend suite** (isolated): from repo root, `.env` moved aside or DB overridden → `python -m pytest backend/tests -q` → all green.
- [ ] **Step 2: Full frontend suite:** `cd frontend && pnpm exec vitest run && pnpm exec tsc -b && pnpm build && pnpm lint` → all green.
- [ ] **Step 3: Clone dry-run:** `bash scripts/dryrun_rebuild.sh` → restore live snapshot to `framewise_dryrun`, run a rebuild on one real source, print before/after counts. **Assert:** total faces/people/clusters for OTHER sources unchanged; the rebuilt source's videos re-discovered; only unreferenced artifact files GC'd; no table lost rows it shouldn't. Save the report to `/tmp/dryrun_report.txt`.
- [ ] **Step 4:** If ALL green AND the dry-run shows no unintended loss → proceed to Task 9. ELSE STOP, write findings to the branch, and report — do not merge.

## Task 9: Merge to master

- [ ] **Step 1:** `git switch master && git merge --no-ff feat/rebuild-on-master -m "feat(sources): async, recoverable source-rebuild redesign (state engine + set-based purge + GC + progress UI)"`.
- [ ] **Step 2:** Re-run the full backend + frontend suites on master post-merge → green.
- [ ] **Step 3:** Report: commits, validation results, the dry-run report, and the live-DB backup path.

## Self-Review

- **Spec coverage:** state engine→T1; purge→T2; GC→T3; orchestrator+scan fusion→T4; API→T5; frontend→T6; migration finalize→T7; TDD suites + clone dry-run gate→T8; single final merge→T9. Phase 0 harness→T0. ✓
- **Placeholders:** none — each task names exact files, the branch source path, the concrete master-side deltas to reconcile, and the verify command. (Code bodies live on the branch by design — this is a port; the plan specifies the adaptations, which is the real work.) ✓
- **Consistency:** `source_ops` interface names (claim/release_to_idle/current_op/force_clear), `_scan_body(s, source_id)->int`, `purge_source_derived(s, source_id)`, `RebuildSourcePayload`, `REBUILD_SOURCE` used consistently across T1–T6. ✓
- **Data-safety:** purge correctness (T2) + clone dry-run (T8) + migration round-trips (T7) + master-untouched-until-T9 all present. ✓
