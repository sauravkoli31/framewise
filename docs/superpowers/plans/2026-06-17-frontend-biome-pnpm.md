# Frontend Toolchain Migration (ESLint → Biome, npm → pnpm) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the frontend's ESLint linting with Biome (lint + format + import organize) and swap npm for pnpm, without changing the dependency tree or runtime behavior. Vite/Vitest are already in place and untouched.

**Architecture:** Three sequential, independently-reviewable commits — (1) npm→pnpm, (2) ESLint→Biome config + lint fixes, (3) one mechanical whole-repo format/import-organize. Each task validates with the toolchain (`tsc`, `vitest`, `vite build`) so behavior is provably preserved.

**Tech Stack:** pnpm 10.20.0, Biome 2.x, Vite 8, Vitest 4, TypeScript ~6, React 19. Node v22.19.0.

## Global Constraints

- Work only inside `frontend/` plus the one repo-root `Makefile` reference. Do **not** stage or modify the unrelated already-modified working-tree files (e.g. `backend/...`, `frontend/src/app/Processing.tsx`, etc.). Stage files explicitly by path in every commit — never `git add -A`.
- Lockfile policy: generate `pnpm-lock.yaml` via `pnpm import` (preserve resolved versions); then delete `package-lock.json`. No dependency upgrades beyond what `pnpm import` preserves.
- Source formatting target = Biome defaults (double quotes, semicolons, 2-space indent) — this matches the existing source style, so churn is minimal.
- No Co-Authored-By / AI attribution footers in commit messages.
- Final gate (run from `frontend/`): `pnpm install` clean · `pnpm exec tsc -b` clean · `pnpm exec vitest run` green · `pnpm build` green · `pnpm lint` green.
- Out of scope: pre-commit hooks, CI, Playwright/e2e config changes, backend, `docs/superpowers/plans/*` history.

---

## File Structure

- `frontend/pnpm-lock.yaml` — **create** (generated from `package-lock.json`).
- `frontend/package-lock.json` — **delete**.
- `frontend/package.json` — **modify** (add `packageManager`, swap deps, update `lint`/`format` scripts).
- `frontend/biome.json` — **create** (lint + format + assist config).
- `frontend/eslint.config.js` — **delete**.
- `frontend/README.md` — **modify** (replace ESLint section with Biome note).
- `Makefile` — **modify** (`test-frontend`: `npx vitest run` → `pnpm exec vitest run`).

---

## Task 1: Migrate npm → pnpm

**Files:**
- Create: `frontend/pnpm-lock.yaml`
- Delete: `frontend/package-lock.json`
- Modify: `frontend/package.json` (add `packageManager`)
- Modify: `Makefile:7`

**Interfaces:**
- Produces: a pnpm-managed `frontend/` where `pnpm install`, `pnpm exec vitest run`, and `pnpm build` work. Later tasks invoke Biome via `pnpm add -D` / `pnpm exec`.

- [ ] **Step 1: Confirm toolchain versions**

Run (from `frontend/`):
```bash
node --version && pnpm --version && corepack --version
```
Expected: `v22.19.0`, `10.20.0`, `0.34.2` (or newer). If `pnpm` is missing, run `corepack enable pnpm` first.

- [ ] **Step 2: Import the existing lockfile**

Run (from `frontend/`):
```bash
pnpm import
```
Expected: creates `pnpm-lock.yaml` from `package-lock.json` ("Importing a package-lock.json … Done"). This preserves the exact resolved versions.

- [ ] **Step 3: Pin the package manager**

In `frontend/package.json`, add a top-level `"packageManager"` field (place it right after `"type": "module",`):
```json
  "packageManager": "pnpm@10.20.0",
```

- [ ] **Step 4: Delete the npm lockfile and install with pnpm**

Run (from `frontend/`):
```bash
rm package-lock.json
rm -rf node_modules
pnpm install
```
Expected: `pnpm install` completes with "Done" and no peer/resolution errors. (Removing `node_modules` ensures it is rebuilt from `pnpm-lock.yaml`, not the npm layout.)

- [ ] **Step 5: Update the Makefile target**

In `Makefile`, change the `test-frontend` recipe:
```makefile
test-frontend:
	cd frontend && pnpm exec vitest run
```

- [ ] **Step 6: Verify the toolchain works under pnpm**

Run (from `frontend/`):
```bash
pnpm exec tsc -b
pnpm exec vitest run
pnpm build
```
Expected: `tsc` no errors; Vitest all tests pass; `vite build` writes `dist/` and exits 0. (ESLint is still present and unchanged in this task — do not run lint here.)

- [ ] **Step 7: Commit**

```bash
git add frontend/pnpm-lock.yaml frontend/package.json Makefile
git rm --cached frontend/package-lock.json
git commit -m "chore(web): migrate npm → pnpm"
```
Verify only those paths are in the commit: `git show --stat HEAD`.

---

## Task 2: Replace ESLint with Biome (config + lint, no reformat yet)

**Files:**
- Create: `frontend/biome.json`
- Delete: `frontend/eslint.config.js`
- Modify: `frontend/package.json` (swap devDeps + `lint`/`format` scripts)
- Modify: `frontend/README.md`

**Interfaces:**
- Consumes: pnpm-managed `frontend/` from Task 1.
- Produces: `frontend/biome.json`; `pnpm lint` = `biome check .` and `pnpm format` = `biome check --write .`. Lint rules pass. **`pnpm lint` (the combined check) stays red until Task 3 applies formatting/import-organize — that is expected and resolved by Task 3.** Task 2's lint gate is the lint-only command `pnpm exec biome lint .`.

- [ ] **Step 1: Swap the dependencies**

Run (from `frontend/`):
```bash
pnpm remove eslint @eslint/js eslint-plugin-react-hooks eslint-plugin-react-refresh typescript-eslint globals
pnpm add -D @biomejs/biome
pnpm exec biome --version
```
Expected: the six ESLint packages leave `devDependencies`; `@biomejs/biome` is added; the version prints (e.g. `2.x.y`). Note the version for Step 2's `$schema`.

- [ ] **Step 2: Create `frontend/biome.json`**

Create `frontend/biome.json` (set the `$schema` version to the value printed in Step 1, e.g. `2.1.2`):
```json
{
  "$schema": "https://biomejs.dev/schemas/2.1.2/schema.json",
  "vcs": {
    "enabled": true,
    "clientKind": "git",
    "useIgnoreFile": true
  },
  "files": {
    "ignoreUnknown": true
  },
  "formatter": {
    "enabled": true,
    "indentStyle": "space",
    "indentWidth": 2
  },
  "linter": {
    "enabled": true,
    "rules": {
      "recommended": true,
      "correctness": {
        "useExhaustiveDependencies": "warn",
        "useHookAtTopLevel": "error"
      }
    }
  },
  "assist": {
    "enabled": true,
    "actions": {
      "source": {
        "organizeImports": "on"
      }
    }
  }
}
```
Rationale: `recommended` ≈ `js.configs.recommended` + `typescript-eslint` recommended; the two `correctness` rules reproduce `eslint-plugin-react-hooks` (rules-of-hooks + exhaustive-deps). `vcs.useIgnoreFile` makes Biome skip `node_modules`/`dist` (both in `frontend/.gitignore`).

- [ ] **Step 3: Validate the config schema**

Run (from `frontend/`):
```bash
pnpm exec biome check . >/dev/null; echo "exit=$?"
```
Expected: Biome runs and reports lint/format diagnostics (non-zero exit is fine here — code isn't formatted yet). It must **not** print a config error like "Found an unknown key" or "unknown rule". If it does, fix the offending key in `biome.json` to match the installed schema, then re-run.

- [ ] **Step 4: Try to preserve the fast-refresh rule (conditional)**

The old config disabled `react-refresh/only-export-components` for `src/components/ui/**`. Biome's equivalent is `style/useComponentExportOnlyModules` (often nursery). Attempt to enable it: add to `linter.rules` a `"style"` block and add an `overrides` array to `biome.json`:
```json
  "linter": {
    "enabled": true,
    "rules": {
      "recommended": true,
      "style": {
        "useComponentExportOnlyModules": "warn"
      },
      "correctness": {
        "useExhaustiveDependencies": "warn",
        "useHookAtTopLevel": "error"
      }
    }
  },
```
and after the `assist` block:
```json
  ,
  "overrides": [
    {
      "includes": ["src/components/ui/**"],
      "linter": {
        "rules": {
          "style": {
            "useComponentExportOnlyModules": "off"
          }
        }
      }
    }
  ]
```
Run: `pnpm exec biome check src/components/ui >/dev/null; echo "exit=$?"`
- **If** Biome accepts it (no "unknown rule"/"requires nursery" config error): keep these additions.
- **If** Biome errors that the rule is unknown or nursery-gated: **revert both additions** (remove the `style` block and the `overrides` array). The rule is then dropped — an accepted minor loss (it only affected HMR ergonomics, per the spec). Leave a one-line comment is not possible in JSON; instead note it in the commit body.

- [ ] **Step 5: Apply safe lint fixes**

Run (from `frontend/`):
```bash
pnpm exec biome lint --write .
```
Expected: Biome applies safe fixes and prints any remaining lint errors it could not auto-fix. This touches lint only — it does **not** reformat or reorder imports.

- [ ] **Step 6: Resolve remaining lint errors manually**

Run: `pnpm exec biome lint . ; echo "exit=$?"`
Expected end state: `exit=0` (no lint errors). For each remaining error, fix the source per Biome's message. If a specific rule is genuinely undesirable for this codebase, downgrade it to `"warn"`/`"off"` in `biome.json` rather than leaving the gate red — but prefer fixing the code.

- [ ] **Step 7: Delete the ESLint config**

Run (from `frontend/`):
```bash
rm eslint.config.js
```

- [ ] **Step 8: Update package.json scripts**

In `frontend/package.json`, replace the `"lint"` script and add `"format"`:
```json
  "scripts": {
    "dev": "vite",
    "build": "tsc -b && vite build",
    "lint": "biome check .",
    "format": "biome check --write .",
    "preview": "vite preview"
  },
```

- [ ] **Step 9: Update README**

In `frontend/README.md`, replace the entire "## Expanding the ESLint configuration" section (and its code blocks/links about ESLint) with:
```markdown
## Linting & formatting

This project uses [Biome](https://biomejs.dev/) for linting, formatting, and
import organizing.

- `pnpm lint` — check lint rules, formatting, and import order (no writes).
- `pnpm format` — auto-fix: apply safe lint fixes, format, and organize imports.

Configuration lives in `biome.json`.
```
Also fix the opening line if it mentions "ESLint rules" (change "and some ESLint rules" → "and Biome for linting/formatting").

- [ ] **Step 10: Verify behavior is preserved**

Run (from `frontend/`):
```bash
pnpm exec biome lint .   # expect exit 0 (lint-only gate for this task)
pnpm exec tsc -b         # expect no type errors
pnpm exec vitest run     # expect all green
pnpm build               # expect success
```
Expected: all pass. (`pnpm lint` / `biome check` will still report *format* diffs — that is resolved in Task 3.)

- [ ] **Step 11: Commit**

```bash
git add frontend/biome.json frontend/package.json frontend/README.md frontend/pnpm-lock.yaml
git rm --cached frontend/eslint.config.js
git commit -m "chore(web): replace ESLint with Biome

Biome (lint + format + import organize) replaces ESLint and its plugins
(@eslint/js, typescript-eslint, react-hooks, react-refresh). Hooks coverage
preserved via correctness/useExhaustiveDependencies + useHookAtTopLevel.
[If Step 4 reverted: note 'react-refresh/only-export-components has no active
Biome equivalent in this version; dropped (HMR-ergonomics only).']"
```
Verify scope: `git show --stat HEAD` lists only those paths.

---

## Task 3: Apply Biome format + organize imports (mechanical)

**Files:**
- Modify: many files under `frontend/` (whole-repo format + import reorder). No config or logic changes.

**Interfaces:**
- Consumes: `biome.json` and scripts from Task 2.
- Produces: a fully Biome-clean tree where `pnpm lint` (`biome check .`) exits 0.

- [ ] **Step 1: Apply formatting and import organization**

Run (from `frontend/`):
```bash
pnpm format
```
Expected: `biome check --write .` reports the number of files formatted/fixed. This is the large mechanical diff.

- [ ] **Step 2: Verify the combined gate is now green**

Run (from `frontend/`):
```bash
pnpm lint ; echo "exit=$?"
```
Expected: `exit=0` — `biome check .` reports no remaining lint/format/import diagnostics.

- [ ] **Step 3: Verify behavior is unchanged after reformat**

Run (from `frontend/`):
```bash
pnpm exec tsc -b
pnpm exec vitest run
pnpm build
```
Expected: `tsc` clean, all tests green, build succeeds. (Formatting + import-organize must not change behavior; if a test fails, inspect the diff for a reordered side-effect import — e.g. a CSS or polyfill import that must precede others — and restore its position manually, then re-run.)

- [ ] **Step 4: Confirm only frontend files changed**

Run (from repo root):
```bash
git status --porcelain | grep -v '^.. frontend/' | grep -vE 'package-lock|eslint.config'
```
Expected: only the pre-existing unrelated modified files appear (the ones from before this work) — the reformat must not have touched anything outside `frontend/`. Do not stage those unrelated files.

- [ ] **Step 5: Commit**

```bash
git add frontend/
git commit -m "style(web): apply Biome format + organize imports"
```
Verify scope: `git show --stat HEAD` lists only `frontend/` files.

---

## Self-Review

**Spec coverage:**
- npm→pnpm (lockfile via `pnpm import`, delete `package-lock.json`, `packageManager`, Makefile) → Task 1. ✓
- ESLint→Biome (remove 6 deps, add `@biomejs/biome`, delete `eslint.config.js`, `biome.json`, scripts, README) → Task 2. ✓
- Hooks-rule preservation + react-refresh conditional → Task 2 Steps 2/4. ✓
- Format + import organize as isolated commit → Task 3. ✓
- Vite/Vitest untouched → no task (verified, documented in plan header). ✓
- Verification gate (`pnpm install`/`tsc`/`vitest`/`build`/`lint`) → distributed across Task 1 Step 6, Task 2 Step 10, Task 3 Steps 2–3. ✓
- "Commit only frontend tooling files, not unrelated working-tree changes" → Global Constraints + explicit `git add <path>` + Task 3 Step 4. ✓

**Placeholder scan:** No TBD/TODO; every code/config step shows full content; conditional (Step 4) specifies both branches. ✓

**Type/name consistency:** Script names (`lint`, `format`), config keys, and commands are consistent across tasks; `pnpm lint` defined once (Task 2 Step 8) and used in Task 3. ✓
