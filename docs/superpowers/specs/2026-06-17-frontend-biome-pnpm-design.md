# Frontend toolchain migration: ESLint → Biome, npm → pnpm

**Date:** 2026-06-17
**Status:** Approved (design)
**Scope:** `frontend/` only (plus repo `Makefile` reference)

## Goal

Replace the frontend's linting and package-management tooling:

- **ESLint → Biome** as both linter *and* formatter *and* import organizer.
- **npm → pnpm** as the package manager.

Vite (bundler/dev server) and Vitest (test runner) are **already in place** and
require no migration — this is the only deviation from the original request,
which named Vite as a target.

## Current state (verified)

- Package manager: **npm** — `frontend/package-lock.json` (~252 KB); `Makefile`
  uses `npx vitest run`. No `yarn.lock` / `pnpm-lock.yaml`.
- Bundler/dev server: **Vite ^8** (`vite`, `vite build`, `@vitejs/plugin-react`,
  `@tailwindcss/vite`) — `frontend/vite.config.ts`. ✅ no change.
- Test runner: **Vitest ^4** (config colocated in `vite.config.ts`). ✅ no change.
- Linter: **ESLint ^10** flat config (`frontend/eslint.config.js`) with
  `@eslint/js`, `typescript-eslint`, `eslint-plugin-react-hooks`,
  `eslint-plugin-react-refresh`, `globals`. The config disables
  `react-refresh/only-export-components` for `src/components/ui/**` (shadcn
  primitives export variant helpers alongside their component).
- Formatter: **none** (no Prettier; formatting is currently unmanaged).
- E2E: Playwright (`playwright.config.ts`) — out of scope.
- Type generation: `openapi-typescript` — unaffected.
- Local toolchain available: Node v22.19.0, pnpm 10.20.0, corepack 0.34.2.
- No CI workflows (`.github/workflows` absent). No husky / lint-staged.
- No repo-level contributor docs reference npm commands except `Makefile` and
  `frontend/README.md` (a Vite-template ESLint blurb). The `docs/superpowers/plans/*`
  history references `npm`/`npx` but is left untouched as historical record.

## Decisions

1. **Biome scope:** lint + format + import organize (full standardization via Biome).
2. **Lockfile generation:** `pnpm import` from the existing `package-lock.json`,
   then `pnpm install` — preserves the exact resolved transitive versions so only
   the package manager changes, not the dependency tree. (Rejected: fresh
   `pnpm install` re-resolving newest-within-ranges — larger surprise surface.)
3. **Biome ruleset:** Biome `recommended` + explicitly-enabled react-hooks
   equivalents (`useExhaustiveDependencies`, `useHookAtTopLevel`), fix what it
   flags. (Rejected: hand-tuning Biome to exactly reproduce ESLint's prior
   strictness — more config, less value.)

## Changes

### A. pnpm migration

- `cd frontend && pnpm import` → generate `pnpm-lock.yaml` from `package-lock.json`.
- `pnpm install` to validate the lockfile resolves and installs cleanly.
- **Delete `frontend/package-lock.json`.**
- Add `"packageManager": "pnpm@10.20.0"` to `frontend/package.json`.
- Add a minimal `frontend/.npmrc` **only if** the default isolated `node_modules`
  layout trips up Vite/Vitest/React 19 at runtime (not expected; add
  `node-linker=hoisted` only as a fallback if a real failure is observed).
- `Makefile`: `test-frontend` target `cd frontend && npx vitest run` →
  `cd frontend && pnpm exec vitest run`.

### B. ESLint → Biome

- Remove devDependencies: `eslint`, `@eslint/js`, `eslint-plugin-react-hooks`,
  `eslint-plugin-react-refresh`, `typescript-eslint`, `globals`.
- Delete `frontend/eslint.config.js`.
- Add devDependency `@biomejs/biome` (2.x).
- Add `frontend/biome.json`:
  - `linter.enabled: true`, rules `recommended` + the react-hooks-equivalent
    correctness rules enabled.
  - `formatter.enabled: true` (whole repo).
  - Import organizing on (Biome 2 assist `source.organizeImports`).
  - `vcs: { enabled: true, clientKind: "git", useIgnoreFile: true }` to respect
    `.gitignore`; ignore `dist`.
  - `overrides` entry for `src/components/ui/**` to replicate the existing
    fast-refresh exception. If Biome's `useComponentExportOnlyModules`
    (react-refresh equivalent) is unavailable/nursery in the pinned version, the
    override is unnecessary and the dropped rule is noted as a minor, accepted
    coverage loss.
- `frontend/package.json` scripts:
  - `"lint": "biome check ."` — lint + format-check + import-check, no writes
    (suitable for the verification gate / future CI).
  - `"format": "biome check --write ."` — auto-fix lint (safe fixes) + format +
    organize imports.
  - `dev`, `build` (`tsc -b && vite build`), `preview` unchanged.
- `frontend/README.md`: replace the "Expanding the ESLint configuration" section
  with a short Biome note (`pnpm lint` / `pnpm format`).

### C. Vite / Vitest

No change. Documented here so reviewers know it was deliberately untouched.

## Commit structure

Three commits keep the mechanical reformat separable from logic/config changes:

1. `chore(web): migrate npm → pnpm` — `pnpm-lock.yaml`, remove `package-lock.json`,
   `packageManager` field, `Makefile`.
2. `chore(web): replace ESLint with Biome` — deps, `biome.json`, scripts, remove
   `eslint.config.js`, fix any *non-formatting* lint findings Biome surfaces.
3. `style(web): apply Biome format + organize imports` — the whole-repo mechanical
   reformat (`pnpm format`), isolated for reviewability.

## Verification gate (all must pass)

Run from `frontend/`:

- `pnpm install` — clean.
- `pnpm exec tsc -b` — no type errors.
- `pnpm exec vitest run` — all tests green.
- `pnpm build` — succeeds.
- `pnpm lint` — green (`biome check` reports no errors).

## Out of scope

- Pre-commit hooks (husky / lefthook / lint-staged).
- CI workflows (none exist).
- Playwright / e2e config, backend, type generation.
- Historical `docs/superpowers/plans/*` command references (kept as-is).
- Any dependency upgrades beyond what `pnpm import` preserves.

## Risks & mitigations

- **Biome surfaces lint errors ESLint didn't** → fix safe-fixable automatically
  (`biome check --write`); manually resolve the rest so `pnpm lint` is green
  before completing commit 2.
- **react-refresh rule has no exact Biome equivalent** → use
  `useComponentExportOnlyModules` if available; otherwise accept the minor loss
  (documented), since it only affected HMR ergonomics.
- **pnpm isolated `node_modules` runtime issue** → fall back to
  `node-linker=hoisted` via `.npmrc` only if an actual failure is observed.
- **Unrelated working-tree changes present** → commits in this migration touch
  only frontend tooling files + `Makefile`; do not stage unrelated modified files.
