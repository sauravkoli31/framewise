# Phase 0 — Definition of Done (gate before module fan-out)

Run `make phase0` from the repo root. All gates must be green before Plans 1–6
(the parallel module tracks) fan out — these prove the frozen contracts and the
walking skeleton are real.

- [ ] `make test-backend` — backend suite green (models, queue concurrency, crash-recovery, API, OpenAPI contract)
- [ ] `make test-frontend` — frontend suite green (typed client, shell, virtualization, optimistic/undo)
- [ ] `make test-e2e` — walking skeleton green (browser → api → queue → worker → UI reflects done, via Playwright)
- [ ] `make docker-smoke` — multi-stage image builds; `/api/health` returns `ok:true`; SPA serves
- [ ] `make egress` — image boots under `--network none` (privacy promise: nothing phones home at startup)
- [ ] `openapi.json` committed at repo root and in sync with the app (`python backend/scripts/export_openapi.py` produces no diff)
- [ ] Alembic `upgrade head` + `downgrade base` both succeed on a seeded DB (covered by `test_migrations.py`)
- [ ] `fixtures/labels.json` committed and `test_fixtures.py` green

When every box is checked, the frozen contracts are real. Fan out the module
plans (Plans 1–6): sources+media, faces, discovery+player, frontend core,
frontend people, integration & hardening.
