# Session Handoff — 2026-06-20 → 2026-06-21

Comprehensive record of discussions, decisions, and changes. Companion to the
persistent memory (`framewise-*` notes). Two features built + a production incident +
recovery + an ML deployment change + dev tooling.

## TL;DR current state
- **Reference-image feature** (`feat/people-reference-image`, the **running** instance): built,
  reviewed, **deployed live**, DB migrated. A crops-404 regression was found + fixed. **Not merged to master.**
- **Rebuild redesign Phase 1** (`feat/rebuild-redesign`, isolated worktree `.claude/worktrees/rebuild`):
  built + reviewed, **NOT merged**, not deployed.
- **Live library** fully recovered after an incident (59,778 faces / 576 clusters); **the 4 person
  names must be re-tagged** in the review queue (manual tags were the only unrecoverable loss).
- **ML now runs over DIRECT LAN** (no SSH tunnel): box mlservice bound `0.0.0.0:8001`, firewall opened,
  `ml.remote_uri=http://192.168.100.130:8001`. **Caveat: the mlservice is currently held by an SSH session
  (not durable) — must be made to autostart on the box.**
- **Makefile run targets added**: `make dev` (API+worker+frontend), `make api/worker/web/build-web`.

---

## 1. Reference-image person search & tagging  (feat/people-reference-image)
Full feature — upload a person's photo → embed (worker, ML) → rank existing clusters by medoid-max
cosine → confirm-tag → photo becomes cover + stored reference embedding. Details in
[[framewise-reference-image]] memory + `docs/superpowers/specs/2026-06-20-people-reference-image-design.md`
(v2) and the plan. Built via 4-persona design review → SDD/TDD → 4-persona final review.

**Decisions made this session (Q&A):** all-three-unified (search/enrich/create); suggest-then-confirm
(reuse review/lock/undo); keep thumbnail + reference embedding; entry points = People page + Person
detail; results grouped-by-cluster; Approach A (rank existing clusters), loose-match sweep deferred.
Design review reshaped it: async embed worker job (ml-free API), atomic undoable review ops,
versions[] guard, reference-poisoning guard (refs feed suggestions only), image-decode caps, biometric
delete path.

**Crops-404 regression (found + fixed this session, commit `01c59af`):** the `CandidateTile`
extraction hardcoded `artifactUrl("crops", sha)`, but both callers feed `hero_sha ?? sample_crops[0]`;
cluster **hero** shas live under the `hero_crops` artifact kind → every hero 404'd. Fix: `CandidateTile`
gained a `kind` prop; `ReviewGroupGrid` + `ReferenceUploadDialog` pass `hero_crops` for heroes.
Root-caused via the API access log (404 shas were all `hero_sha`; served 200 under `hero_crops`).
**Lesson:** the backend serves the SPA from `frontend/dist`; a source/HMR fix doesn't reach users on
:8000 until `pnpm build` + restart (the "that didn't work" moment).

**Status:** deployed on the live instance; DB migrated (see §4). NOT merged to master.

## 2. Production incident + recovery + DB cleanup  (the rebuild data-loss event)
- **Incident:** the OLD `POST /sources/{id}/rebuild` ran `purge_source` synchronously with a per-sha
  `COUNT` over **unindexed** sha columns (~130k full table scans) in one txn. The browser timed out, the
  user re-clicked, the handler committed anyway → **wiped 59,778 faces / 576 clusters / 4 named-person
  tags** on source 6 (`/Users/sauravkoli/Movies/test`). Video files survived.
- **Recovery:** the auto-enqueued re-scan reprocessed all 272 videos on the GPU → faces/clusters fully
  regenerated (back to 59,778 / 576). **Only the 4 person names were unrecoverable** (manual tags) — must
  be re-named in the review queue.
- **Collateral DB cleanup:** the legacy test suite, run against the live PG via `backend/.env`, had
  seeded **142 junk Source rows** (93× `/x`, garbage-label `~/Movies` entries, pytest temp dirs) + **147
  orphan persons** (6/16–17). Cleaned via the app's `purge_source` + an FK-safe orphan sweep; only source
  6 + real data remain.
- **DB-safety guard added** (`backend/tests/conftest.py` + `test_db_safety_guard.py`, commit on the
  reference branch; cherry-picked to the rebuild branch): `pytest_configure` redirects any non-test DB to a
  throwaway SQLite (or hard-aborts with `FRAMEWISE_TEST_DB_STRICT=1`) — tests can no longer hit the live PG.
  See [[framewise-test-env-gotchas]].

## 3. Rebuild redesign Phase 1  (feat/rebuild-redesign — worktree, NOT merged)
Designed the ideal fix (full record in [[framewise-rebuild-redesign]] +
`docs/superpowers/specs/2026-06-20-rebuild-redesign-design.md` v3 + `plans/2026-06-20-rebuild-phase1.md`).
**Decisions:** full-ideal scope, Phases 1–3; identity preserve-and-reattach by default
(auto-assign-high-confidence, Phase 2); **`source_ops` state engine** as the spine (the user's idea — a
DB-backed compare-and-swap FSM). 4-persona design review (all REVISE-FIRST → folded in: ml-free, the
regenerable-vs-irreplaceable split, locking, set-based purge, the ML 8-point auto-lock gate). Built Phase 1
(15 tasks, SDD/TDD, per-unit reviews) + 2-persona final review (fixed: rescan-wedge, busy-spin,
unbatched-orphan overflow, FE stale-row, paused_reason). **30 commits, 132 backend + 295 FE tests.**
Phase 2–3 (identity preservation) forward-designed only. **NOT merged, not deployed.** Has its own
migration (`sources.op_*` + sha indexes → `c3d4e5f6a7b8`) that is NOT applied to the live DB.

## 4. Operational changes (live instance)
- **alembic upgrade head** on the live `framewise` PG: hit a **half-applied state** — `person_references`
  already existed (from an earlier `create_all`) but `cover_crop_sha` was missing and the version was still
  `a2b3c4d5e6f7`. Reconciled cleanly: added the one missing column + `alembic stamp b1c2d3e4f5a6`. Live DB
  now at head **`b1c2d3e4f5a6`** (`person_references` + `people.cover_crop_sha`).
- **Started the full app** (API :8000, worker, frontend) from `feat/people-reference-image`; rebuilt the
  SPA so :8000 serves the fixed build.
- **ML moved from SSH tunnel → DIRECT LAN.** On the box: stopped the loopback mlservice, relaunched via
  `C:\Users\Nasas\framewise-ml\run_mlservice.bat` (which already binds `--host 0.0.0.0`, sets the token +
  CUDA paths); user opened Windows firewall **TCP 8001 inbound**. Mac config flipped:
  `ml.remote_uri = http://192.168.100.130:8001` (was `127.0.0.1:8001` via tunnel). Verified direct
  `/v1/hardware` → 200, `using_gpu:true`. **⚠️ The mlservice is currently running held by an SSH session
  (temporary bootstrap) — NOT durable.** User must run `run_mlservice.bat` on the box / add it to
  `shell:startup` to make it independent. Security: traffic + token now plain HTTP over the LAN (token-guarded).
- **Makefile run targets** (commit `846c250`): `make dev` (API+worker+frontend, Ctrl+C stops all),
  `make api`, `make worker`, `make web`, `make build-web`. Backend targets load `backend/.env`.

## 5. Open follow-ups / pending decisions
- **Re-tag the 4 people** in the review queue (their tags were lost in the incident).
- **Make the box mlservice durable** (autostart `run_mlservice.bat`) so direct-LAN ML survives reboot/logoff
  and doesn't depend on an SSH session.
- **Merge decisions** (user keeps these — [[framewise-workflow]]): `feat/people-reference-image` and
  `feat/rebuild-redesign` are both unmerged. The DB-safety guard could be cherry-picked to master independently.
- **Rebuild Phase 2–3** (identity preservation) is forward-designed, not built.
- Optional: multi-select reference upload (currently one photo per upload); durable encrypted tunnel
  (autossh/LaunchAgent) if reverting from plain-LAN.

## 6. Key facts / gotchas surfaced
- Backend serves the SPA from `frontend/dist` → after FE changes, `pnpm build` + restart (HMR/:5173 ≠ :8000).
- `backend/.env` points `FRAMEWISE_DATABASE_URL` at the **live Postgres** + `FRAMEWISE_DATA_DIR=~/.framewise/data`.
- Reference upload's embed step uses the ML service; the matching/search is pure local cosine (no ML).
- Multiple reference photos per person are supported (additive) and improve **suggestions/matching**, NOT
  the clustering grouping (refs are excluded from clustering/auto-assign/auto-merge by design).
- No `ruff` in the backend venv → use `uvx ruff check --select F`.
- NO `Co-Authored-By` footers on commits ([[no-coauthored-by]]).
