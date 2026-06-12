# Review Hero Flow + Full shadcn Re-skin — Design

**Date:** 2026-06-11
**Status:** Implemented on branch `review-hero-reskin` (2026-06-12) — all 4 stages shipped, phase0 + golden gates green. One deliberate refinement during implementation: the queue/API carries `hero_sha` (URL built client-side via `artifactUrl`), and provisional-person hiding ships via the confirmed-person filter rather than NULL cluster `person_id`.

## Goal

Two user-facing outcomes, delivered as one staged effort:

1. **Review hero flow.** Review no longer drops the user into a dense grid of every
   face. Each unreviewed group lands as a single large **hero portrait** —
   auto-selected for "clearly shows a face, in high res" — with a filmstrip of
   upcoming groups. Clicking the hero (or Enter) expands into the existing
   full review screen (grid + selection + name/merge combobox).
2. **Full app re-skin** on a standard design system: **shadcn/ui** on
   **Tailwind v4**, dark-only, **calm** aesthetic (shadcn's restrained
   transitions; no Aceternity / motion library — user picked "Calm" over
   "Balanced"/"Showy" from live samples).

## Decisions made during brainstorming

| Decision | Choice |
|---|---|
| Landing layout | **C — hero spotlight + filmstrip** (one group at a time; small strip of upcoming heroes), over A (deck only) and B (gallery wall) |
| Hero picker | **Existing ML signals** — `det_score × bbox_area`, `quality_flags == 0`, + Laplacian sharpness check; no new model/weights |
| Re-skin scope | **Full app, this round** (all pages), staged page-by-page |
| Visual intensity | **Calm** — pure shadcn polish; Aceternity omitted |
| Tailwind | **Upgrade v3 → v4** (CSS-first config) as the foundation step |
| Staging | **Approach 1 — pilot-then-sweep**: foundation → backend hero → new Review (pilot) → page sweep; each stage independently green and mergeable |

## Architecture

### Stage 1 — Foundation (Tailwind v4 + shadcn, zero visual change)

- Tailwind v3 → v4: drop `tailwind.config.js` + PostCSS config; use
  `@tailwindcss/vite`; theme moves into CSS `@theme` block in `index.css`.
- shadcn init (new-york style, dark-only): `components.json`, `lib/utils.ts`
  (`cn()`), `components/ui/` directory, Radix deps.
- Map the existing dark palette (current `surface`/`accent`/etc. tokens) onto
  shadcn CSS variables (`--background`, `--card`, `--popover`, `--accent`,
  `--border`, …) so every page renders **visually identical** after this stage.
- jsdom test setup gains Radix shims (pointer-capture, `scrollIntoView`,
  `ResizeObserver`) ready for later stages.
- Definition of done: all existing frontend tests pass unchanged; `make phase0` green.

### Stage 2 — Backend hero selection & serving

**Selection** (new `backend/framewise/faces/hero.py`):

- Candidates: the cluster's faces with `quality_flags == 0` (fall back to all
  faces if none qualify), ranked by `det_score × bbox_area`, top **K = 5**.
- For each candidate in rank order: load its stored **1280px detection frame**
  (`DetectionFrame.image_sha`, artifact kind `DETECTION`), crop an expanded
  portrait box around `Face.bbox` (~2.2× bbox, slight headroom bias, clamped to
  frame bounds), compute Laplacian variance on the face region; accept the
  first candidate above the sharpness threshold, else keep the sharpest of the K.
- Save the crop via `save_image_bytes` under a new `ArtifactKind.HERO`
  (content-addressed JPEG, same serving path scheme as crops).

**Storage / caching:**

- `FaceCluster` gains nullable `hero_face_id` and `hero_sha` columns.
  Clusters are ephemeral (wiped on recluster), so no migration backfill needed.

**When computed:**

- **Eagerly** at the tail of the recluster job (worker = the dedicated writer;
  ~tens of ms per cluster, background job time is acceptable).
- **Lazy fallback** in `GET /api/clusters/{cid}/hero` for clusters that predate
  the feature or whose hero face was ejected/reassigned (API is the sanctioned
  rare second writer). If `hero_face_id` is no longer in the cluster, recompute.

**API surface:**

- `review_list` (`GET /api/clusters/review`) items gain `hero_url`
  (nullable — frontend falls back to `sample_crops[0]`).
- `GET /api/clusters/{cid}/hero` → `{face_id, hero_url}` (computes + caches on
  miss; 404 only if the cluster doesn't exist; a cluster with no usable faces
  returns `{face_id: null, hero_url: null}`).

**Failure chain:** unreadable detection-frame artifact → next candidate; all
candidates fail → sharpest available; no faces → no hero (`hero_url: null`)
and the frontend uses `sample_crops[0]`, then a placeholder.

### Stage 3 — New Review experience (pilot page for the design system)

Local state `expanded: boolean` alongside the existing pointer/queue logic.

**Landing (per group, default state):**

- Centered hero portrait (~3:4, large), badge overlay: `N faces · M videos`.
- Quick actions under the hero: **Review & name (Enter)** · Same as "X" (P) ·
  Skip (S) · Not a person (X).
- **"Up next" filmstrip**: heroes of the following ~5 groups (from `hero_url`
  on the queue payload — zero extra requests), click to jump
  (reuses `jumpTo`), `+N` overflow chip.
- **Faces are NOT fetched while landing** (`enabled: expanded && !!current`) —
  skipping groups no longer pays the load-all-faces cost.

**Expanded (click hero or Enter; Esc / "‹ Back" collapses):**

- Today's full review screen, re-skinned: face grid + selection toolbar +
  tile-size slider + Name⇄Merge combobox + quick actions.
- All existing behavior preserved: load-ALL-faces, default select-all,
  subset-assign via `face_ids`, optimistic-concurrency 409 handling, undo.

**Rhythm:** after any action (name / not-a-person / skip), the queue advances
and the next group shows its **landing**; Enter immediately re-expands for
keyboard-heavy sessions. Arrow keys, S, X, P work from both states; A
(select all) only when expanded. Combobox autofocus happens on expand, not on
landing (so letter shortcuts work on the landing).

**Transitions:** calm — fade/scale via shadcn/Tailwind transitions; no motion
library.

### Stage 4 — Page-by-page sweep

Migrate each page to shadcn primitives, behavior-preserving, one page per
task/commit: Home, Library, People, VideoDetail (player chrome stays),
Settings, Activity, Sources. Component mapping:

| Current | shadcn |
|---|---|
| NameCombobox (custom) | Command-based combobox — must keep: opens only on input, fuzzy search, Name⇄Merge semantics, auto top/bottom placement |
| ImageSizeSlider | Slider |
| FilterMenu / SortMenu / TypeFilter / SizeFilter | DropdownMenu / Select |
| StatusChip | Badge |
| Toast (custom, with Undo) | sonner (action button = Undo) |
| ad-hoc buttons | Button variants |
| VideoCard / panels | Card |
| VirtualGrid / VirtualList | unchanged (tanstack-virtual, not a design-system concern) |

## Testing

- **Stage 1:** existing suite must pass **unchanged** (the stage's whole point).
- **Stage 2 (pytest):** ranking (det_score × area ordering; quality filter +
  fallback), bbox expansion clamped at frame edges, sharpness fallback
  (blurry top pick → next candidate), recluster integration (heroes populated),
  lazy endpoint (cache hit, recompute on ejected hero, no-face cluster),
  `review_list` carries `hero_url`.
- **Stage 3 (vitest):** landing renders hero + quick actions without fetching
  faces; expand loads faces + selects all; Esc collapses; filmstrip jump;
  keyboard parity (Enter/Esc/arrows/S/X/P/A); after-action returns to next
  landing; hero fallback to sample crop.
- **Stage 4:** per-page test updates only where markup assertions change.
- Every stage ends with `make phase0`; golden-path e2e re-run after Stage 3.

## Non-goals

- No new ML models or weights (detector score is the ML signal).
- No Aceternity/motion-library dependency.
- No light mode.
- No change to clustering, identity, or review semantics (name/merge/eject/undo
  flows untouched).
- Player internals untouched.

## Risks

- **Tailwind v4 migration** is the widest-blast-radius step — hence it ships
  alone with a "visually identical, tests unchanged" bar.
- **Radix + jsdom** friction (pointer events) — mitigated by shims in Stage 1.
- **NameCombobox regression risk** — its hand-tuned behaviors (open-on-type,
  placement) are spelled out above as must-keeps with tests.
