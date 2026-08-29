# Source-Rebuild Redesign — Safe Integration onto master (Design Spec)

**Status:** approved (design); spec pending user review (user delegated continuation while away).
**Date:** 2026-06-24

## Goal

Land the source-"Rebuild" redesign (currently on `feat/rebuild-redesign`, 30 commits, ~6k LOC) onto `master` **with zero data loss and zero risk to the live library**. `master` has since rewritten the scan pipeline, so the branch (101 commits behind, built on `d45753c`) cannot be cleanly git-merged or git-rebased — a prior attempt hit deep semantic conflicts (scan-handler design divergence), an Alembic duplicate-revision collision (`b1c2d3e4f5a6`), and multiple heads.

## Approach (decided)

**Port, don't drag.** Treat `feat/rebuild-redesign` + its spec (`docs/superpowers/specs/2026-06-20-rebuild-redesign-design.md`) + its phase-1 plan (`docs/superpowers/plans/2026-06-20-rebuild-phase1.md`) as the **authoritative design reference**, and **re-implement the feature against master's *current* code**, TDD'd, on a fresh integration branch. Never merge/rebase the old branch. The original branch stays untouched as reference.

- **Integration branch:** `feat/rebuild-on-master`, branched from current `master` (`18952b7`).
- **Cadence (decided):** ONE integration branch; build all phases there; validate the whole thing (TDD suites + clone dry-run); a **single final merge to master** only after the gate passes.
- **Validation (decided):** test-first per phase (unit + integration on synthetic data) AND a **clone-of-live dry-run** as the pre-merge gate.

## Invariants (non-negotiable)

1. **`master` and live data are untouched until the final, gated merge.** All code lives on `feat/rebuild-on-master`.
2. **No merge to master unless BOTH:** (a) full backend + frontend suites green, AND (b) the clone dry-run proves zero unintended data loss (row counts reconcile).
3. **If any gate cannot be met, stop** — leave the integration branch for review; do not merge.
4. The clone dry-run touches live only **read-only** (`pg_dump` snapshot); the rebuild runs against a restored **scratch** DB, never the live `framewise` DB.
5. The live DB is **backed up** (`pg_dump`) before the dry-run and before the eventual real first use.

## Phase breakdown (build order on the integration branch; each TDD'd)

**Phase 0 — Harness & baseline.** Snapshot live PG (`pg_dump framewise`) + record baseline row counts (videos/faces/people/face_clusters/jobs/artifacts on disk). Build the clone-restore + count-assert harness (restore snapshot → scratch DB `framewise_dryrun`).

**Phase 1 — `source_ops` state engine** (additive, no behavior change). Port: op-state columns on `sources` (`op_worker_id`/`op_lease_until`/`op_job_id`) via a NEW migration chained on master's current head with a **fresh, collision-free revision id**; state enums + pure transition table; compare-and-swap `claim`/`release`/`current_op`; stale-op `reclaim` + `force_clear`. Files: `framewise/sources/source_ops.py`, migration, model columns. Tests: transitions, CAS, reclaim, serialization.

**Phase 2 — Set-based chunked purge** *(DATA-LOSS-CRITICAL)*. Port `purge_source_derived` (chunked, FK-ordered, set-based) + library-wide orphan-sha computation + sha-column indexes migration. **Reconcile to master's CURRENT schema and its `abs_path`-keyed scan/tombstone model** (branch was `content_hash`-keyed). Exhaustive tests: purge deletes ONLY the target source's derived rows; people/clusters spanning sources survive; content-addressed artifacts only removed when unreferenced library-wide; orphan-sha set is exactly correct. This phase gets the heaviest test investment.

**Phase 3 — Deferred artifact-GC sweeper.** Port `artifact_gc.py` — removes orphaned thumbnail/crop/frame files only when no surviving row references the sha; bounded/chunked. Tests: never deletes a referenced file; removes only true orphans.

**Phase 4 — Async `REBUILD_SOURCE` job + orchestrator** *(CONCURRENCY-CRITICAL)*. Port the resume-by-state, lease-fenced orchestrator + `REBUILD_SOURCE` job type/payload. **Fuse the `source_ops` wrapper with master's CURRENT scan body** (path-based upsert returning `needs`, `PROBE`+`HASH_VIDEO` enqueue, availability/mass-tombstone guards, lease heartbeat) factored into a `_scan_body` helper. Explicitly reconcile `src.status` vs the op-state machine (decide single source of truth; document it). Replace master's PG advisory-lock scan/purge mutual-exclusion with the state engine consistently. Tests: resume-by-state, lease fencing, scan/rebuild/delete cannot race, worker excludes correctly.

**Phase 5 — API.** Port onto master's current sources router: async rebuild endpoint (`202` + coalesce-by-status + typed confirm), rebuild-progress endpoint + `paused_reason "waiting on ML"`, `force-clear`. Tests: async/progress/force-clear API tests adapted to current router.

**Phase 6 — Frontend.** Port onto master's CURRENT settings sub-route layout (`settings/SourcesSettings.tsx`, not the old monolithic `Settings.tsx`): async rebuild client + progress hook + typed-confirm + progress badge. Tests: component + hook tests.

**Phase 7 — Migration chain finalize.** Verify a single linear Alembic chain on master's head, no duplicate revision ids, `alembic heads` == 1; upgrade→downgrade→upgrade round-trips green; fix order-dependent alembic tests (revision-anchored downgrades, not positional `-1`).

**Phase 8 — Validation gate.** Full backend suite (isolated DB) + full frontend suite, both green. Then the **clone dry-run**: restore live snapshot → scratch DB, run a rebuild on a real source, assert before/after counts (no unintended deletions; faces/clusters correctly rebuilt; orphan GC only removed unreferenced files). Manual smoke of the async rebuild + progress UI.

**Phase 9 — Merge.** Only if Phase 8 fully passes: merge `feat/rebuild-on-master` → `master`. Otherwise stop and report.

## Data-safety specifics

- **Migrations:** every new migration chained on master's head with a fresh unique revision id (resolves the `b1c2d3e4f5a6` collision); upgrade+downgrade tested on retired embedded database; `pg_dump` backup before any live apply.
- **Purge/tombstone correctness** is the #1 data-loss vector — reconciled to master's `abs_path` model, with set-based deletes scoped strictly to the target source, and content-addressed artifacts protected by a library-wide reference check before GC.
- **Rollback:** integration branch isolated; master untouched until the final merge; live DB `pg_dump` backup retained.

## Out of scope (YAGNI)

The branch's deferred Phases 2–3 (identity forward-design / ML auto-lock gate) — only the rebuild redesign ("Phase 1" of the branch's plan) is in scope here.

## Testing strategy

TDD per phase (test-first). Backend tests run isolated (the project's `tmp_db_url`/scratch-DB fixtures; note the known `.env`-leak hazard — run from repo root or with DB overridden so tests never hit live PG). Frontend via vitest + MSW. Plus the Phase-8 clone dry-run as the final no-data-loss proof.
