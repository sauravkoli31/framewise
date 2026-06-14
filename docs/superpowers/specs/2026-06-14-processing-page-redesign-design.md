# Processing Page Redesign — List / Grid Views with Switcher

**Date:** 2026-06-14
**Status:** Approved (design), pending implementation plan
**Scope:** Frontend only (`frontend/`). No backend or API changes.

## Problem

The Processing page (`/processing`) shows videos as they move through the
ingest pipeline (probe → thumbnail → sample frames → detect faces). The current
card has three problems the user called out:

1. **Too cramped / busy** — each `VideoProgressCard` packs a small 128px
   thumbnail beside a four-segment stepper with tiny per-step labels and
   durations. At 20+ videos the page becomes a wall of busy mini-steppers.
2. **Visually dull** — it reads like a task manager, not part of a
   media-first app.
3. **Card-in-card nesting** — `SourceProgressCard` wraps each source's grid of
   video cards inside another bordered card, which feels heavy and nested.

## Goals

- Calmer, less cluttered per-video presentation.
- More polished, on-brand with the dark Framewise aesthetic.
- Remove the card-in-card source nesting.
- Give the user **two views** they can switch between:
  - **List** (default) — dense, scannable rows.
  - **Grid** — thumbnail-forward poster cards.
- Better grouping UX: sources become quiet section dividers, not nested cards.
- **Paginate** the video list with a numbered pager instead of one long scroll,
  reusing the existing `Pagination` component (the same one Library uses).

## Non-Goals

- No backend/API changes. Everything renders from the existing
  `ProgressSnapshot` payload.
- No change to the global `Shell` layout for other pages.
- No new per-step ETA breakdown; we keep using the existing per-video
  `eta_seconds`.
- Hover-to-play video preview on posters is **out of scope** (possible
  follow-up; the Library's `useHoverPreview` could be reused later).
- No infinite scroll. The pager is **client-side** — `useProgressStream`
  already returns the full snapshot, so we slice locally rather than adding a
  paginated API (unlike Library, which pages server-side).

## Current State (for reference)

- `frontend/src/app/Processing.tsx` — page; renders header + maps
  `data.sources` to `SourceProgressCard`. Container is full-bleed
  (`mx-[calc(50%_-_50vw)] px-8`) from a prior change — **kept**.
- `frontend/src/components/SourceProgressCard.tsx` — bordered card per source:
  collapsible label, source progress bar, invalid-files list, and a responsive
  grid of `VideoProgressCard`.
- `frontend/src/components/VideoProgressCard.tsx` — thumbnail + four-segment
  stepper card. Hides the `CLUSTER` step. Running bar already uses
  `bg-success animate-blink` (green blink) from a prior change.
- Data: `useProgressStream()` → `ProgressSnapshot` (`frontend/src/lib/api/models.ts`):
  - `ProgressVideo`: `id, filename, valid, current_step, eta_seconds,
    thumbnail_sha, container, size, duration, width, height, steps[]`.
  - `ProgressStep`: `name (PROBE|THUMBNAIL|SAMPLE_FRAMES|DETECT_FACES|CLUSTER),
    state (done|running|pending|failed), duration_s`.
  - `ProgressSource`: `label, counts{discovered,valid,invalid,pending,done},
    percent_done, eta_seconds, invalid_files[], videos[]`.
  - `totals`, `rates.calibrated` on the snapshot.

## Design Overview

```
Processing.tsx  (owns view state + persistence + page; full-bleed container)
├─ Page header
│   ├─ eyebrow "Scan" + title "Processing"
│   ├─ summary line  (GLOBAL counts + ETA, derived from totals)
│   ├─ overall progress bar  (totals.percent_done)
│   └─ ProcessingViewToggle   (List | Grid)  ─ right aligned
├─ flatten sources → ordered videos[] (each item keeps its source meta)
├─ slice to current page (PAGE_SIZE), then group the slice by source
├─ for each source-group ON THIS PAGE:
│   └─ SourceSection  (quiet divider, NOT a card)
│       ├─ divider header: label · "n/m done"  (FULL-source counts)
│       ├─ invalid-files warnings (when that source renders on this page)
│       └─ body:
│            view === "list" → VideoProgressRow[]      (List)
│            view === "grid" → VideoProgressPoster[]    (Grid)
├─ "Showing X–Y of Z videos" caption
└─ Pagination  (Previous · 1 2 … N · Next)  — hidden when ≤ 1 page
```

### Components

**`Processing.tsx`** — page container.
- Calls `useProgressStream()` and `useProcessingView()`.
- Owns the **page** number, read from the URL (`?page=`) via `useSearchParams`,
  exactly like `Library.tsx` (page 1 stays out of the URL). Clamps to
  `[1, pageCount]`; if the snapshot shrinks below the current page, falls back
  to the last valid page.
- Renders the shared header (title, **global** summary counts/ETA, overall
  progress bar, and `ProcessingViewToggle`).
- **Flattens** `data.sources` into one ordered `{video, source}[]` (source
  order preserved, videos in snapshot order), slices it to the current page
  (`PAGE_SIZE = 24`), then **groups the page slice by source** (consecutive
  runs) and renders a `SourceSection` per group with that group's subset.
- Renders the "Showing X–Y of Z videos" caption and `<Pagination>` below the
  list; both hidden when there is a single page.
- Preserves loading + "No sources yet" empty states.
- Keeps the full-bleed container (`mx-[calc(50%_-_50vw)] px-8 py-6`).
- Switching view does **not** reset the page (item count is identical).

**`useProcessingView()`** — hook in `frontend/src/hooks/useProcessingView.ts`.
- Returns `[view, setView]` where `view: "list" | "grid"`.
- Initializes from `localStorage["framewise.processing.view"]`, default
  `"list"`. SSR/jsdom-safe (`typeof window` guard); ignores unknown values.
- Persists on change. Single source of truth so the page stays presentational.

**`ProcessingViewToggle`** — `frontend/src/components/ProcessingViewToggle.tsx`.
- Props: `value: "list" | "grid"`, `onChange(v)`.
- Segmented control: two `<button>`s (List ▤ / Grid ▦) with inline SVG icons +
  text labels, wrapped in `role="group" aria-label="View"`.
- Each button sets `aria-pressed`; active button uses the accent
  (`bg-primary text-primary-foreground`), inactive is muted with hover.
- `data-testid="processing-view-toggle"`; buttons
  `data-testid="view-list"` / `"view-grid"`.

**`SourceSection`** — `frontend/src/components/SourceSection.tsx`
(replaces `SourceProgressCard`).
- Props: `source: ProgressSource`, `videos: ProgressVideo[]` (the subset of this
  source's videos that fall on the current page), `view`.
- Renders a **quiet divider header** (no card border): source `label`, a
  hairline rule, and a right-aligned `done/discovered done` count taken from the
  **full** `source.counts` (not the paged subset).
- Drops the per-source progress bar (the page now has an overall bar) and the
  collapse toggle (it conflicts with paging). Keeps the `invalid_files` warning
  list under the header, shown whenever this source renders on the current page.
- Body renders `VideoProgressRow` list or `VideoProgressPoster` grid over the
  passed-in `videos` subset, by `view`.
- Purely presentational — it does not know about pagination; `Processing` hands
  it the already-sliced subset.

**`VideoProgressRow`** (View A — List) —
`frontend/src/components/VideoProgressRow.tsx`.
- Props: `video: ProgressVideo`.
- Grid row: `[thumbnail 56×32] [filename + meta] [status label + slim track] [eta]`.
- Single slim progress track replaces the four-segment stepper. Plain-English
  status label ("Detecting faces", "Done", "Queued", "Failed", "Invalid").
- Running fill: green flowing stripe (`fw-run-fill`) + blinking label pip;
  done: solid `bg-primary`; failed: `bg-destructive`; pending/invalid: no fill.
- ETA on the right while running (`~21s`), `retry` for failed, em-dash otherwise.
- Hover highlights the row.

**`VideoProgressPoster`** (View B — Grid) —
`frontend/src/components/VideoProgressPoster.tsx`
(supersedes `VideoProgressCard`).
- Props: `video: ProgressVideo`.
- `aspect-video` thumbnail (`artifactUrl("thumbnails", thumbnail_sha)`,
  `object-cover`, lazy) with a bottom scrim, matching Library `VideoCard` polish
  (`rounded-[12px]`, `hover:-translate-y-[3px]`, `hover:border-hair2`).
- Overlays: status chip top-left (uppercase, blinking pip while running),
  duration chip bottom-right, thin progress bar pinned to the poster bottom
  (green while running, teal done, red failed).
- Below the poster: truncated filename + a status line
  ("Detecting faces · ~21s" while running, else the status label).

**Shared helpers** — `frontend/src/lib/progress.ts` (new; pure functions, unit
tested). Both cards and the row import these so logic isn't duplicated:
- `STEP_LABELS`, `HIDDEN_STEPS` (CLUSTER), `visibleSteps(video)`.
- `videoState(video): "running" | "done" | "pending" | "failed" | "invalid"`.
- `statusLabel(video): string` (plain-English current step / Done / Queued /
  Failed / Invalid).
- `progressPercent(video): number` (0–100 for the single track).
- `shortDuration(s)` / `formatEta(s)` (moved from `VideoProgressCard`).

### State derivation (`videoState`)

Evaluated over **visible** steps (CLUSTER excluded), in priority order:
1. `video.valid === false` → `"invalid"`.
2. any visible step `state === "failed"` → `"failed"`.
3. `current_step` present and not hidden, or any visible step `running` →
   `"running"`.
4. all visible steps `done` → `"done"`.
5. otherwise → `"pending"`.

### Progress percent (`progressPercent`)

`total = visibleSteps.length` (normally 4). `done = count(state === "done")`.
- `done` state → `100`.
- `failed` → `round(100 * doneBeforeFailed / total)`.
- `running` → `round(100 * done / total)`; the flowing-stripe animation conveys
  that the current step is in motion past that boundary.
- `pending` / `invalid` → `0` (no fill rendered).

### Switcher behavior

- Default **List**. Persisted in `localStorage["framewise.processing.view"]`.
- Switching re-renders the same data in the other view; header, counts, overall
  progress, source dividers, and current page are unaffected.
- A subtle fade-in on the swapped body is acceptable but optional (respect
  reduced motion).

### Pagination

- `PAGE_SIZE = 24` videos per page (one constant for both views, so the page
  count is stable when switching). Adjustable in one place.
- `page` is owned by `Processing.tsx` from the URL `?page=` (page 1 omitted),
  matching `Library.tsx`. `Pagination` stays purely presentational
  (`page` / `pages` / `onPageChange`) and renders nothing at ≤ 1 page.
- Flattening order = source order from the snapshot, videos in snapshot order.
  A source with more than `PAGE_SIZE` items, or straddling a page boundary,
  splits across pages; its divider re-appears at the top of the next page.
- **Live updates:** as the stream mutates totals, the page slice updates in
  place. `page` is clamped to `[1, pageCount(total, PAGE_SIZE)]`; if the total
  shrinks past the current page, it drops to the last valid page. List order is
  stable (snapshot order) so items don't jump pages unless their state group
  reorders server-side.
- Two small pure helpers added to `frontend/src/lib/pagination.ts` (next to the
  existing `pageRange`) for reuse + unit testing:
  - `pageCount(total: number, size: number): number` → `max(1, ceil(total/size))`.
  - `pageSlice<T>(items: T[], page: number, size: number): T[]`.

## Styling / Design Tokens

In `frontend/src/index.css` (Tailwind v4 `@theme`):
- `--success: #22c55e` and `--animate-blink` already exist (prior change).
- **Add** `--warning: #fbbf24` + `--color-warning: var(--warning)` to give
  `"invalid"` (unsupported/corrupt file) a distinct amber treatment, separate
  from `"failed"` (red pipeline error).
- **Add** a running-fill component class for the List track, e.g.
  `@layer components { .fw-run-fill { background: repeating-linear-gradient(
  90deg, var(--success), var(--success) 9px,
  color-mix(in srgb, var(--success) 45%, transparent) 9px,
  color-mix(in srgb, var(--success) 45%, transparent) 18px);
  background-size: 32px 100%; animation: fw-flow 1s linear infinite; } }`
  with `@keyframes fw-flow { to { background-position: 32px 0 } }`.
- Extend the existing `@media (prefers-reduced-motion: reduce)` block to set
  `.fw-run-fill { animation: none }` (alongside the existing `.animate-blink`).

## Accessibility

- Toggle: `role="group"`, `aria-label="View"`, per-button `aria-pressed`,
  visible focus ring (`ring` token); buttons are natively keyboard-focusable.
- Status is always conveyed by **text label**, not color alone.
- Running stripe + blink disabled under `prefers-reduced-motion`; the static
  green fill + label still communicate state.
- Thumbnails carry `alt={filename}`; posters keep filename as visible text.

## Testing

New / updated Vitest + Testing Library tests:
- `lib/progress.test.ts` — `videoState`, `statusLabel`, `progressPercent` across
  done / running / pending / failed / invalid, and that `CLUSTER` is excluded.
- `hooks/useProcessingView.test.ts` — defaults to `list`, reads/writes
  localStorage, ignores invalid stored values.
- `components/__tests__/ProcessingViewToggle.test.tsx` — renders two buttons,
  `aria-pressed` tracks `value`, `onChange` fires with the other view.
- `lib/pagination.test.ts` — add cases for `pageCount` (incl. empty → 1) and
  `pageSlice` (slice math, out-of-range page).
- `components/__tests__/Processing.test.tsx` (update existing 2 tests) —
  renders header + default List rows; clicking Grid swaps to posters
  (assert by testid) and persists; sources render as dividers (no nested card);
  with > `PAGE_SIZE` videos only the page-1 subset renders and the pager shows;
  navigating to page 2 updates the slice and the `?page=` URL; a source that
  spans the page boundary shows its divider on both pages.
- Build + typecheck (`tsc -b`) and `eslint` clean.

## Files

- **Add:** `lib/progress.ts`, `hooks/useProcessingView.ts`,
  `components/ProcessingViewToggle.tsx`, `components/SourceSection.tsx`,
  `components/VideoProgressRow.tsx`, `components/VideoProgressPoster.tsx`, and
  their tests.
- **Reuse (no change):** `components/Pagination.tsx` — already presentational
  and used by Library.
- **Modify:** `app/Processing.tsx` (flatten + paginate + `?page=` URL state),
  `lib/pagination.ts` (add `pageCount` + `pageSlice`), `index.css` (warning
  token + flow animation).
- **Remove:** `components/SourceProgressCard.tsx`,
  `components/VideoProgressCard.tsx` (replaced by `SourceSection` +
  `VideoProgressPoster`); delete/retarget any tests that referenced them.

## Open Questions

None blocking. Grid running indicator is a **solid green** bottom bar + blinking
status chip (as shown in the approved mockup); the animated stripe is List-only.
