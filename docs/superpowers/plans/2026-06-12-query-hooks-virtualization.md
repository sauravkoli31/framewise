# Query Hooks + Virtualization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Move all inline React Query calls into typed domain hooks under `src/hooks/queries/`, and window-render the four heavy surfaces (FaceGrid, People grid, Activity logs, PeopleStrip) with TanStack Virtual — zero UX/behavior change.

**Architecture:** Five domain hook modules own query keys + cache policy + invalidation bundles; `client.ts` stays pure transport. `VirtualGrid` (already render-prop generic) gains window-scroll mode + aspect-derived row heights and absorbs FaceGrid + People; `VirtualList` gains follow-output for the Activity log; PeopleStrip gets a horizontal virtualizer.

**Tech Stack:** React 19, @tanstack/react-query v5, @tanstack/react-virtual v3, Vitest + RTL + MSW, Playwright (golden).

**Spec:** `docs/superpowers/specs/2026-06-12-query-hooks-virtualization-design.md`

**Status: COMPLETE (2026-06-12)** — all 10 tasks executed; stage reviews caught and fixed: a straight-vs-curly apostrophe regression, a useSaveWatch invalidation that didn't exist before, the PeopleStrip inter-chip gap + badge clearance. Gates (phase0 + golden) green.

**Branch:** create `query-hooks-virtual` off `master` before Task 1.

**Hard rules for every task:**
- All `data-testid`s, roles, accessible names, visible text, URL behavior unchanged. Existing tests pass with at most the jsdom virtual-measurement fallback pattern already used in `VirtualGrid.tsx:29-32`.
- Query KEY VALUES move verbatim — same arrays, same prefixes — so cache/invalidation semantics are identical. (Read `client.ts`'s `qk` and `qkReview` exports first and copy the literals.)
- NEVER `git add -A` from the repo root (unrelated untracked files exist) — add explicit paths.
- After each task: `npx vitest run` green + `npm run build` green + commit.
- All frontend commands run from `frontend/`.

---

## Stage A — Domain query hooks

### Task 1: `hooks/queries/people.ts` (pattern-setter) + migrate consumers

**Files:**
- Create: `frontend/src/hooks/queries/people.ts`
- Modify: `frontend/src/app/People.tsx`, `frontend/src/app/Review.tsx` (people read), any other `fetchPeople`/`qk.people` consumer (`grep -rn "fetchPeople\|qk.people" src/ --include="*.tsx"`)
- Test: existing page tests are the contract (no new test file needed; hooks are exercised via MSW through the pages)

- [x] **Step 1: Read first** — `src/lib/api/client.ts` (the `qk` export + `fetchPeople`/`renamePerson`), `src/app/People.tsx`, the `grep` above for every consumer.

- [x] **Step 2: Create the module.** The exact shape (adjust only the key literals to match what `qk` actually contains — copy verbatim):

```ts
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchPeople, renamePerson } from "../../lib/api/client";

/** Canonical people query key — moved verbatim from client.ts `qk.people`. */
export const peopleKeys = {
  list: ["people"] as const,
};

/** All known people (staleTime matches the previous inline usage — check the
 *  People.tsx/Review.tsx call sites; if none set staleTime, set none here). */
export function usePeople() {
  return useQuery({ queryKey: peopleKeys.list, queryFn: fetchPeople });
}

export function useRenamePerson(opts?: { onSuccess?: () => void; onError?: (e: unknown) => void }) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) => renamePerson(id, name),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: peopleKeys.list });
      opts?.onSuccess?.();
    },
    onError: opts?.onError,
  });
}
```

IMPORTANT pattern rules established here (apply to ALL later hook modules):
- The hook module imports fetchers from `client.ts`; nothing else imports them.
- Mutations take an optional `{ onSuccess, onError }` and run their invalidation bundle BEFORE the caller's onSuccess.
- Whatever invalidations the component performed inline today move into the hook EXACTLY (no more, no fewer). Read the call site before writing the hook.

- [x] **Step 3: Migrate consumers.** Replace inline `useQuery({queryKey: qk.people, queryFn: fetchPeople})` with `usePeople()`, and the People.tsx rename mutation with `useRenamePerson({...})` (component keeps its local editing state; only data/invalidations move).

- [x] **Step 4: Verify + commit**

```bash
npx vitest run && npm run build
git add src/hooks src/app src/components src/lib && git commit -m "refactor(frontend): people domain query hooks"
```

### Task 2: `hooks/queries/videos.ts` + migrate Home/Library/VideoResults/VideoDetail

**Files:**
- Create: `frontend/src/hooks/queries/videos.ts`
- Modify: `frontend/src/app/Home.tsx`, `frontend/src/app/Library.tsx` (if it queries), `frontend/src/components/VideoResults.tsx`, `frontend/src/app/VideoDetail.tsx`
- Test: existing page tests (Library.test.tsx is the heavyweight contract)

- [x] **Step 1: Read** every consumer (`grep -rn "fetchVideos\|fetchFeed\|fetchVideoDetail\|saveWatch\|qk\." src/app src/components`) and the `qk` literals.

- [x] **Step 2: Create the module** following the Task 1 pattern. Hooks: `useVideos(filters)` (mirror today's key derivation from filters EXACTLY — read VideoResults; ADD `placeholderData: keepPreviousData` from `@tanstack/react-query` — this is one of the two deliberate behavior additions in the spec), `useFeed()`, `useVideoDetail(id)`, `useSaveWatch()` (mutation; check what today's call invalidates — likely nothing — keep identical). Export `videoKeys` with the verbatim literals.

- [x] **Step 3: Migrate consumers; Step 4: Verify** — Library tests are sensitive to query-param behavior; they must pass UNCHANGED. The `keepPreviousData` addition must not break the empty-state tests (it only affects transitions; if a test asserts an intermediate loading state that no longer occurs, STOP and report rather than weakening the test).

```bash
npx vitest run && npm run build
git add src/hooks src/app src/components && git commit -m "refactor(frontend): videos domain query hooks (+keepPreviousData on filtered lists)"
```

### Task 3: `hooks/queries/review.ts` + migrate Review.tsx and Shell badge

**Files:**
- Create: `frontend/src/hooks/queries/review.ts`
- Modify: `frontend/src/app/Review.tsx`, `frontend/src/app/Shell.tsx` (the inline `useReviewTotal` at ~line 11 moves into the module), `frontend/src/app/People.tsx` (review banner total, if it queries the summary), `frontend/src/components/PeopleStrip.tsx` (if it reads the review summary)
- Test: `src/app/__tests__/Review.test.tsx` + `Shell.test.tsx` are the contract

- [x] **Step 1: Read** `Review.tsx` end-to-end (it has: queue infinite query with auto-page-all effect; faces infinite query gated on `expanded`; lazy hero query; name/nap/undo mutations + `reloadAfterAction`), plus `qkReview` literals and every `qkReview` consumer.

- [x] **Step 2: Create the module.** Required exports (signatures fixed; bodies move the EXACT logic from Review.tsx):

```ts
export const reviewKeys = {
  queue: ["clusters", "review"] as const,            // verbatim from qkReview.queue
  summary: ["clusters", "review", "summary"] as const,
  clusterFaces: (cid: number) => ["clusters", cid, "faces"] as const,
  clusterHero: (cid: number) => ["cluster-hero", cid] as const,  // verbatim from Review.tsx
};

/** Whole-backlog queue: pages itself to exhaustion (the auto-fetch effect moves
 *  here from Review.tsx). Returns { items, total, isLoading }. */
export function useReviewQueue(): { items: ClusterReviewItem[]; total: number; isLoading: boolean };

/** ALL faces of a cluster, paged to exhaustion while enabled.
 *  Returns { faces, loaded } where loaded === !!data && !hasNextPage. */
export function useClusterFaces(cid: number, opts: { enabled: boolean }): { faces: ClusterFace[]; loaded: boolean };

/** Lazy hero for queue rows with hero_sha null (staleTime Infinity, enabled gating). */
export function useClusterHero(cid: number, heroSha: string | null | undefined): { heroSha: string | null };

/** First-page+total summary for the nav badge / banner (moves from Shell.tsx). */
export function useReviewTotal(): number;

/** Mutations. Each performs today's reloadAfterAction bundle: invalidate
 *  reviewKeys.queue (prefix-invalidates summary), peopleKeys.list, and
 *  reviewKeys.clusterFaces(cid); then calls the caller's onSuccess with the
 *  server result so the component can manage toast/lastNamed state. */
export function useNameCluster(cid: number, opts: { onSuccess: (r: NameResult, pick: NamePick & { face_ids?: number[] }) => void; onError: (e: unknown) => void });
export function useNotAPerson(cid: number, opts: { onSuccess: (r: { undo_token: string }) => void; onError: (e: unknown) => void });
export function useUndoAction(opts: { onSuccess: () => void; onError: (e: unknown) => void; cid: number });
```

Notes:
- `useNameCluster`'s `mutationFn` must keep the version + conditional-face_ids semantics — but the CONDITION (`expanded && facesLoaded`) is component knowledge: the hook's mutate signature takes the already-built payload `{ pick, face_ids? , version }` (component decides face_ids inclusion exactly as today). Do NOT move that condition into the hook.
- The auto-page-all effects move into the hooks (`useEffect` inside the hook is fine).
- `selKeyRef`/selection/pointer/toast/keyboard stay in Review.tsx untouched.

- [x] **Step 3: Migrate** Review.tsx + Shell.tsx (+ banner/strip summary readers) to the hooks. Review.tsx should shrink meaningfully but its JSX and handlers stay put.

- [x] **Step 4: Verify + commit**

```bash
npx vitest run src/app/__tests__/Review.test.tsx && npx vitest run && npm run build
git add src/hooks src/app src/components && git commit -m "refactor(frontend): review domain query hooks (queue/faces/hero/mutations)"
```

### Task 4: `hooks/queries/sources.ts` + `jobs.ts`; delete `qk`/`qkReview` from client.ts

**Files:**
- Create: `frontend/src/hooks/queries/sources.ts`, `frontend/src/hooks/queries/jobs.ts`
- Modify: `frontend/src/app/Settings.tsx`, `frontend/src/components/JobsIndicator.tsx`, `frontend/src/lib/api/client.ts`
- Test: Settings/JobsIndicator existing tests

- [x] **Step 1:** Read Settings.tsx (sources list + add/rescan/rebuild/delete mutations + their invalidations) and JobsIndicator (jobs summary polling — keep the exact `refetchInterval`). Create both modules on the Task 1 pattern (`sourceKeys`, `jobKeys` verbatim).
- [x] **Step 2:** Migrate consumers.
- [x] **Step 3:** Remove the now-unused `qk`/`qkReview` exports from `client.ts`; `grep -rn "from \"../lib/api/client\"\|from \"../../lib/api/client\"" src/app src/components` — remaining client imports in components should be types/`ApiError` only (judge each; fetchers belong to hooks now; `artifactUrl` lives in `lib/format` and is fine).
- [x] **Step 4:**

```bash
npx vitest run && npm run build && npm run lint
git add src/hooks src/app src/components src/lib && git commit -m "refactor(frontend): sources+jobs hooks; client.ts is pure transport"
```

---

## Stage B — Virtualization

### Task 5: VirtualGrid window-mode + aspect rows (TDD)

**Files:**
- Modify: `frontend/src/components/VirtualGrid.tsx`
- Test: `frontend/src/components/__tests__/VirtualGrid.test.tsx` (extend)

Current VirtualGrid (52 lines): render-prop generic, `minColWidth`+ResizeObserver column derivation, fixed `rowHeight` prop, container-scroll only, jsdom fallback at lines 29-32. Needed extensions:

- [x] **Step 1: Failing tests** for the new API:

```tsx
it("derives square row height from measured width when aspect is given", ...);
// width 400, gap 8, minColWidth 92 -> cols=4, cellW=(400-3*8)/4=94, aspect=1 -> rowHeight≈94
// assert the row transform/size reflects cellW + gap (mock clientWidth via the
// existing ResizeObserver/clientWidth pattern in this test file)

it("window mode renders rows positioned relative to the element offset", ...);
// window: true -> no internal overflow container (no height:100% scrollbox);
// uses useWindowVirtualizer with scrollMargin = element offsetTop
```

- [x] **Step 2: Implement.** New optional props (back-compatible — VideoResults keeps working unchanged):

```ts
export function VirtualGrid<T>({ items, columns, minColWidth, rowHeight, aspect, gap = 12, window: useWindow = false, renderItem }: {
  items: T[]; columns: number; minColWidth?: number;
  /** Fixed row height (existing behavior) — ignored when `aspect` is set. */
  rowHeight?: number;
  /** Cell aspect (w/h). When set, rowHeight = measuredCellWidth / aspect. */
  aspect?: number;
  gap?: number;
  /** Scroll with the page (useWindowVirtualizer) instead of an inner scrollbox. */
  window?: boolean;
  renderItem: (item: T, index: number) => ReactNode;
})
```

Implementation notes:
- Track measured container width in state (the ResizeObserver already exists — also record `width`); `cellW = (width - (cols-1)*gap) / cols`; `effectiveRowHeight = aspect ? Math.floor(cellW / aspect) : rowHeight!`.
- `window` mode: `useWindowVirtualizer({ count: rowCount, estimateSize: () => effectiveRowHeight + gap, overscan: 4, scrollMargin: parentRef.current?.offsetTop ?? 0 })`; outer div has NO height/overflow style; rows translate by `row.start - v.options.scrollMargin`.
- Keep the jsdom fallback (`MODE === "test"` rows-render-all) for BOTH modes.
- `estimateSize` depends on `effectiveRowHeight` — call `v.measure()` in an effect when it changes so the virtualizer re-measures after a resize/slider change.

- [x] **Step 3:** `npx vitest run src/components/__tests__/VirtualGrid.test.tsx` then full suite + build. Commit `feat(ui): VirtualGrid window-scroll mode + aspect-derived rows`.

### Task 6: FaceGrid → VirtualGrid (window mode)

**Files:**
- Modify: `frontend/src/components/FaceGrid.tsx`
- Test: existing `FaceGrid.test.tsx`, `ImageSizeSlider.test.tsx` (asserts gridTemplateColumns interplay — read it; adapt the MECHANISM only if it asserts the CSS string, keeping the meaning "slider changes tile size"), `Review.test.tsx`

- [x] **Step 1:** Rewrite FaceGrid's container to delegate layout:

```tsx
export function FaceGrid({ faces, selected, onToggle, tileMin = 72 }: { ... }) {
  return (
    <div data-testid="face-grid">
      <VirtualGrid items={faces} columns={4} minColWidth={tileMin} aspect={1} gap={6} window
        renderItem={(f) => <FaceTile f={f} on={selected.has(f.id)} onToggle={onToggle} />} />
    </div>
  );
}
```

Extract the existing tile button JSX verbatim into a local (non-exported) `FaceTile` — classes, aria-pressed, aria-labels, ✓/↩ overlays IDENTICAL. `data-testid="face-grid"` stays on the wrapper.

- [x] **Step 2:** Run FaceGrid/ImageSizeSlider/Review test files; the jsdom fallback renders all rows so selection tests behave as before. If `ImageSizeSlider.test.tsx` asserted `gridTemplateColumns` on the face-grid element, update it to assert the equivalent observable (e.g. the row's `gridTemplateColumns: repeat(N, ...)` inside the virtual grid, or the tile count per row at a mocked width) — meaning preserved: bigger tileMin ⇒ fewer columns.
- [x] **Step 3:** Full suite + build; commit `perf(review): windowed FaceGrid via VirtualGrid`.

### Task 7: People grid → VirtualGrid (window mode)

**Files:**
- Modify: `frontend/src/app/People.tsx`
- Test: existing `People.test.tsx`

- [x] Replace the `repeat(auto-fill,minmax(${tile}px,1fr))` grid with `<VirtualGrid items={people} minColWidth={tile} aspect={3/4 — measure the real card: cover is square + text rows; compute aspect from the current card so heights match} window …>` rendering the existing PersonCard JSX unchanged (extract local `PersonCard` if not already one). Cards aren't square — pick `aspect` so the row height fits cover (square, width-wide) + name row + count row (~width/1 + 52px); if a pure aspect can't express it, extend usage with `rowHeight` computed from tile: `rowHeight = tile + 56` and pass `rowHeight` instead of `aspect` — VirtualGrid already recomputes when props change. Keep banner/rename/testids intact. Suite + build green; commit `perf(people): windowed people grid`.

### Task 8: Activity log → VirtualList with follow-output (TDD)

**Files:**
- Modify: `frontend/src/components/VirtualList.tsx`, `frontend/src/app/Activity.tsx`
- Test: `frontend/src/components/__tests__/VirtualList.test.tsx` (extend), `Activity.test.tsx`

- [x] **Step 1: Failing test** — VirtualList gains `followOutput?: boolean`:

```tsx
it("scrolls to the last item when followOutput and items grow", ...);
// render with followOutput, rerender with more items, assert scrollToIndex
// behavior via the virtualizer (in jsdom: spy on Element.prototype.scrollTo or
// assert the container scrollTop was advanced — pick the observable the
// existing VirtualList test file uses for scrolling, read it first)
```

- [x] **Step 2: Implement** — inside VirtualList: `useEffect(() => { if (followOutput && items.length) v.scrollToIndex(items.length - 1, { align: "end" }); }, [items.length, followOutput])`. Add the same jsdom render-all fallback used by VirtualGrid (`MODE === "test"`) if the existing tests rely on items being present.
- [x] **Step 3:** Activity.tsx: replace the `logs.map(...)` inside the `h-72` panel with `<VirtualList items={logs} estimateSize={18} followOutput={autoScroll} renderItem={(l) => (existing line JSX verbatim)} />`, keeping `data-testid="log-panel"`, classes, level colors, and removing the manual `logRef` scroll effect (the follow prop replaces it; the auto-scroll TOGGLE stays).
- [x] **Step 4:** Suite + build; commit `perf(activity): virtualized log panel with follow mode`.

### Task 9: PeopleStrip horizontal virtualization

**Files:**
- Modify: `frontend/src/components/PeopleStrip.tsx`
- Test: existing `PeopleStrip`-covering tests (find them: `grep -rln "PeopleStrip\|people-strip" src --include="*.test.tsx"`)

- [x] The chip row (`data-testid="people-strip-scroll"`, `overflow-x-auto`) becomes the scroll element of a `useVirtualizer({ horizontal: true, count: chips.length, estimateSize: () => 150, overscan: 8 })`. Chips vary in width (names) — use `measureElement` on each chip (`ref={v.measureElement}` + `data-index`) so real widths replace the estimate. Both chip kinds (named person / unnamed group) render exactly as today (same classes/aria-pressed/testids). jsdom fallback: render all when `getVirtualItems()` is empty in test mode (same pattern). Keep the AND/OR toggle outside the virtualized row untouched.
- [x] Suite + build; commit `perf(library): horizontal virtualization for PeopleStrip`.

---

## Stage C — Gates

### Task 10: Full gates + cleanup

- [x] `npx vitest run` + `npm run lint` + `npm run build` green.
- [x] `grep -rn "useQuery\|useInfiniteQuery\|useMutation" src/app src/components --include="*.tsx"` → ONLY hits should be inside `src/hooks/` (and none in app/components). Any straggler gets migrated.
- [x] From repo root: `make phase0` then `make golden` (isolated ephemeral-port servers) — both green. Golden clicks face tiles + People links: real-browser windowed rendering must keep in-view items clickable.
- [x] Commit any stragglers: `git add frontend/src && git commit -m "refactor(frontend): final hook-migration stragglers"`.

**Done = branch `query-hooks-virtual` ready to merge.**
