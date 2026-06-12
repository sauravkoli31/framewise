# Query Hooks + Virtualization — Design

**Date:** 2026-06-12
**Status:** Implemented on branch `query-hooks-virtual` (2026-06-12) — gates green; awaiting merge.

## Goal

Two performance/architecture improvements, zero UX change:

1. **Domain query hooks.** All ~35 inline `useQuery`/`useInfiniteQuery`/`useMutation`
   calls across 10 files move into typed, reusable hooks under
   `src/hooks/queries/`. Components stop importing `fetchX`/`qk` directly;
   `src/lib/api/client.ts` remains the pure transport layer.
2. **TanStack Virtual everywhere it pays.** Windowed rendering for the four
   surfaces the user selected: **FaceGrid** (Review), **People grid**,
   **Activity log panel**, **PeopleStrip** (Library).

## Decisions

| Decision | Choice |
|---|---|
| Hook architecture | **A — domain modules** (`hooks/queries/{review,people,videos,sources,jobs}.ts`), over a single `api.ts` god-file or bare `queryOptions` factories (used internally where helpful) |
| Virtualization scope | FaceGrid + People grid + Activity logs + PeopleStrip (all four) |
| Behavior | Contract-preserving: testids, roles, keyboard flows, golden e2e unchanged |

## Architecture

### 1. Hooks layer — `src/hooks/queries/`

One file per API domain. Each owns its **query keys** (moved out of
`client.ts`'s `qk`/`qkReview`), its **cache policy**, and its **invalidation
bundles**:

- `review.ts` — `useReviewQueue()` (infinite, auto-page-all, exposes flat
  `items` + `total`), `useClusterFaces(cid, { enabled })` (infinite,
  auto-page-all, exposes flat `faces` + `loaded`), `useClusterHero(cid, heroSha)`
  (enabled only when `heroSha == null`, `staleTime: Infinity`),
  `useReviewTotal()` (moves out of `src/app/Shell.tsx:11` where it's defined inline today),
  mutations: `useNameCluster(cid)`, `useNotAPerson(cid)`, `useUndoAction()` —
  each takes `{ onSuccess, onError }` callbacks and performs the
  queue/people/faces invalidation bundle internally (what `reloadAfterAction`
  does today).
- `people.ts` — `usePeople()` (staleTime 5s as today), `useRenamePerson()`.
- `videos.ts` — `useVideos(filters)` (adds `placeholderData: keepPreviousData`
  so Library filter changes don't flash empty), `useVideoDetail(id)`,
  `useFeed()`, `useWatch()`.
- `sources.ts` — `useSources()`, `useAddSource()`, `useRescanSource()`,
  `useRebuildSource()`, `useDeleteSource()`.
- `jobs.ts` — `useJobsSummary()` (polling config as today).

Rules:
- Components import ONLY from `hooks/queries/*` (and `useActivityStream`,
  `useTileSize`, which stay as-is).
- `client.ts` keeps the fetchers; `qk`/`qkReview` are deleted from it once all
  consumers migrate (keys live beside their hooks).
- Component-local state (toast, pointer, selection, lastNamed) stays in the
  components — hooks surface data + callbacks only.
- No behavior change: same keys, same staleTimes (plus the two deliberate
  additions: `keepPreviousData` on videos, nothing else new).

### 2. Virtualization

- **`VirtualGrid` generalized** (`src/components/VirtualGrid.tsx`): from
  VideoCard-specific to a render-prop windowed grid:
  `{ items: T[], tileMin: number, gap: number, aspect: number, renderItem(item, idx) }`.
  Column count derives from measured container width (ResizeObserver); rows are
  virtualized via `useVirtualizer` (row height = tile width / aspect + gap).
  The tile-size slider keeps working because `tileMin` is an input. Existing
  VideoResults usage migrates to the generic API.
- **FaceGrid** consumes the generic grid (square tiles, aspect 1). A
  1,000-face cluster renders ~3 rows of DOM. Selection (toggle, aria-pressed,
  ✓ overlay), `data-testid="face-grid"`, and the select-all default are
  untouched.
- **People grid** consumes the generic grid (person cards). Rename form +
  banner unchanged.
- **Activity log panel** renders through the existing `VirtualList`,
  preserving `data-testid="log-panel"`, mono styling, level colors, and the
  auto-scroll toggle (follow mode = `scrollToIndex(last)` on new lines when
  enabled).
- **PeopleStrip** gets a horizontal `useVirtualizer` over the chips
  (`horizontal: true`); AND/OR toggle and selection semantics unchanged.

### 3. jsdom / test strategy

Virtualizers measure 0×0 in jsdom and render nothing. The existing
VirtualGrid/VirtualList tests already solve this (measurement shim /
`initialRect`) — the generic grid keeps that affordance and FaceGrid/People/
Activity/PeopleStrip tests reuse it. Existing page tests must pass with at
most that shim added; assertions are not weakened.

New tests: generic VirtualGrid windowing math (columns × rows for given
width/tileMin, only visible rows mounted), FaceGrid virtual selection,
Activity follow-mode, PeopleStrip horizontal windowing.

Gates: full vitest + `make phase0` + `make golden` (the e2e clicks face tiles
and People links — in-view items are real DOM in a real browser).

## Non-goals

- No API/backend changes.
- No new data fetched, no prefetching (can be a follow-up).
- No UX/visual changes beyond identical-looking windowed scrolling.
- `useActivityStream` (SSE) internals untouched — only its log rendering.

## Risks

- **FaceGrid keyboard/selection interplay**: select-all operates on the data
  array, not the DOM — unaffected by windowing. Watched by existing Review
  tests.
- **Auto-scroll follow mode** is the fiddliest piece (virtualizer +
  scroll-to-bottom); covered by a dedicated test.
- **Review.tsx mutation extraction** must not change the 409/undo flows —
  existing Review tests are the contract.
