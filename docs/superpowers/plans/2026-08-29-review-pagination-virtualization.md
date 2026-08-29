# Review Pagination and Virtualization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep the identity Review screen bounded and responsive by combining globally ordered API pages with incremental React Query loading and `@tanstack/react-virtual` rendering.

**Architecture:** The review endpoint owns global `largest` and `match` ordering before slicing each cursor page. The frontend keeps isolated infinite-query caches per person/sort, fetches only the first page initially, and asks for more data from virtual-grid range events, boundary navigation, or the explicit full-backlog “Select all” action.

**Tech Stack:** FastAPI, SQLAlchemy, pytest, React 19, TypeScript, TanStack React Query, TanStack React Virtual, Vitest, Testing Library, MSW.

**Spec:** `docs/superpowers/specs/2026-08-29-review-pagination-virtualization-design.md`

## Global Constraints

- Keep the existing opaque offset cursor and server page size of 50.
- `largest` remains the default ordering and preserves its current tie-breakers.
- `match` ordering is global, not a sort of only the rows loaded in the browser.
- Person-filtered ordering continues to be defined by `suggested_person`.
- Fast Confirm is bounded to the first globally ranked match page.
- “Select all” keeps full-backlog semantics but only loads all pages after the explicit click.
- Do not add another virtualization dependency; use the existing `@tanstack/react-virtual`-backed `VirtualGrid`.
- Use tests-first red/green cycles for every production behavior change.

---

## File Map

- `backend/framewise/api/routers/faces.py`: validate review sort, build globally ordered pages, and preserve person filtering.
- `backend/tests/test_api_review_pagination.py`: API ordering, cursor, validation, and filter regression tests.
- `frontend/src/lib/api/client.ts`: encode cursor/person/sort review query parameters.
- `frontend/src/hooks/queries/review.ts`: isolated incremental queue caches and explicit page-loading helpers.
- `frontend/src/hooks/queries/__tests__/review.test.tsx`: hook-level request and page-draining behavior.
- `frontend/src/components/VirtualGrid.tsx`: report when the rendered range approaches the loaded end.
- `frontend/src/components/__tests__/VirtualGrid.test.tsx`: exactly-once end-range callback coverage.
- `frontend/src/components/ReviewGroupGrid.tsx`: connect virtualization to page loading and render loading/error/retry state.
- `frontend/src/app/Review.tsx`: coordinate largest/match/person queues, navigation, Fast Confirm, and bulk loading.
- `frontend/src/app/__tests__/Review.test.tsx`: user-visible pagination and interaction regressions.
- `frontend/src/lib/reviewSort.ts`: retain only Fast Confirm classification helpers after server ordering becomes authoritative.
- `openapi.json`: regenerated API contract containing the new `sort` parameter.

---

### Task 1: Globally Ordered Review API Pages

**Files:**
- Create: `backend/tests/test_api_review_pagination.py`
- Modify: `backend/framewise/api/routers/faces.py`

**Interfaces:**
- Consumes: `safe_decode_cursor(cursor)`, `encode_cursor(offset)`, `cluster_suggestions(session, cluster_ids)`, and existing review response serialization.
- Produces: `GET /clusters/review?sort=largest|match&cursor=...&suggested_person=...` with unchanged `{items, next_cursor, total}` shape.

- [ ] **Step 1: Write failing API tests for global match ordering and cursor continuation**

Create fixtures that seed more than `PAGE` unreviewed clusters and monkeypatch `cluster_suggestions` with deterministic scores. Assert that `sort=match` returns the highest 50 scores on page one, the remaining IDs after `next_cursor`, and no overlap:

```python
def test_review_match_sort_is_global_across_cursor_pages(client, seeded_clusters, monkeypatch):
    scores = {cid: float(cid) for cid in seeded_clusters}
    monkeypatch.setattr(
        "framewise.faces.suggest.cluster_suggestions",
        lambda _s, ids: {
            cid: [{"person_id": 1, "name": "Known", "score": scores[cid], "confidence": "strong"}]
            for cid in ids
        },
    )
    first = client.get("/api/clusters/review", params={"sort": "match"}).json()["data"]
    second = client.get(
        "/api/clusters/review",
        params={"sort": "match", "cursor": first["next_cursor"]},
    ).json()["data"]
    expected = sorted(seeded_clusters, reverse=True)
    assert [row["cluster_id"] for row in first["items"]] == expected[:50]
    assert [row["cluster_id"] for row in second["items"]] == expected[50:]
```

- [ ] **Step 2: Write failing validation and precedence tests**

Assert `sort=unknown` returns 422, omitted sort preserves largest ordering, and `suggested_person` produces the same filtered score order with either `sort` value.

- [ ] **Step 3: Run the new tests and verify RED**

Run:

```bash
cd backend
PYTHONPATH=. /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend/.venv/bin/pytest -q tests/test_api_review_pagination.py
```

Expected: failures because `sort` is not validated and match pages are not globally ordered.

- [ ] **Step 4: Implement the minimal server ordering**

Use a literal query type and keep the existing largest SQL path:

```python
from typing import Literal

ReviewSort = Literal["largest", "match"]

def review_list(
    cursor: str | None = None,
    suggested_person: int | None = None,
    sort: ReviewSort = "largest",
):
    ...
```

For general `match`, load eligible clusters, compute suggestions once for that request, batch live-video counts, then sort with this exact key before cursor slicing:

```python
def match_key(cluster: FaceCluster) -> tuple[float, int, int, int]:
    top = (suggestions.get(cluster.id) or [None])[0]
    score = float(top["score"]) if top else -1.0
    return (-score, -video_counts.get(cluster.id, 0), -cluster.size, cluster.id)
```

Keep the `suggested_person` path authoritative when that filter is present. Serialize suggestions and counts from the same request-local maps.

- [ ] **Step 5: Run focused backend tests and verify GREEN**

Run:

```bash
cd backend
PYTHONPATH=. /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend/.venv/bin/pytest -q tests/test_api_review_pagination.py tests/test_api_clusters.py tests/test_api_review_suggestions.py tests/test_api_review_samples.py
```

Expected: all selected tests pass.

- [ ] **Step 6: Commit the API slice**

```bash
git add backend/framewise/api/routers/faces.py backend/tests/test_api_review_pagination.py
git commit -m "feat(api): paginate globally sorted review queues"
```

---

### Task 2: Incremental Review Query Contract

**Files:**
- Modify: `frontend/src/lib/api/client.ts`
- Modify: `frontend/src/hooks/queries/review.ts`
- Modify: `frontend/src/hooks/queries/__tests__/review.test.tsx`

**Interfaces:**
- Consumes: Task 1 query parameters and `ReviewQueueResponse`.
- Produces: `fetchReviewQueue({cursor, suggestedPerson, sort})` and `useReviewQueue({person, sort, enabled})` returning `items`, `firstPageItems`, `total`, `hasNextPage`, `isFetchingNextPage`, `isFetchNextPageError`, `fetchNextPage`, and `loadAll`.

- [ ] **Step 1: Write a failing fetcher test for sort encoding**

Add an MSW assertion that:

```ts
await fetchReviewQueue({ cursor: "c2", suggestedPerson: 7, sort: "match" });
expect(seen.searchParams.get("cursor")).toBe("c2");
expect(seen.searchParams.get("suggested_person")).toBe("7");
expect(seen.searchParams.get("sort")).toBe("match");
```

- [ ] **Step 2: Write failing hook tests proving no eager drain and explicit loading**

Return page one with `next_cursor: "p2"`; after initial settle assert one request. Call `fetchNextPage`, assert exactly two requests and both pages flattened. In a separate test call `loadAll` over three cursors and assert the resolved array contains every item.

- [ ] **Step 3: Run hook/fetcher tests and verify RED**

Run:

```bash
cd frontend
pnpm exec vitest run src/lib/api/__tests__/fetchers.test.ts src/hooks/queries/__tests__/review.test.tsx
```

Expected: failures because the fetcher uses positional parameters, the hook drains automatically, and loading helpers are absent.

- [ ] **Step 4: Implement the typed fetcher options**

```ts
export type ReviewSort = "largest" | "match";
export type ReviewQueueParams = {
  cursor?: string | null;
  suggestedPerson?: number;
  sort?: ReviewSort;
};

export function fetchReviewQueue(params: ReviewQueueParams = {}) {
  const p = new URLSearchParams();
  if (params.cursor) p.set("cursor", params.cursor);
  if (params.suggestedPerson != null)
    p.set("suggested_person", String(params.suggestedPerson));
  if (params.sort) p.set("sort", params.sort);
  return apiGet<ReviewQueueResponse>(`/clusters/review${p.size ? `?${p}` : ""}`);
}
```

- [ ] **Step 5: Implement the incremental hook and explicit `loadAll` loop**

Remove the auto-page `useEffect`. Include person and sort in the query key, disable unused queue variants with `enabled`, and make each helper return the newly flattened snapshot:

```ts
export type ReviewQueueOptions = {
  person?: number;
  sort?: ReviewSort;
  enabled?: boolean;
};

const flatten = (data: InfiniteData<ReviewQueueResponse> | undefined) =>
  data?.pages.flatMap((page) => page.items) ?? [];

const fetchNextPage = useCallback(async () => {
  const result = await queueQ.fetchNextPage();
  return flatten(result.data);
}, [queueQ.fetchNextPage]);

const loadAll = useCallback(async () => {
  let result = queueQ.data;
  while (result?.pages.at(-1)?.next_cursor) {
    const next = await queueQ.fetchNextPage();
    result = next.data;
  }
  return flatten(result);
}, [queueQ.data, queueQ.fetchNextPage]);
```

- [ ] **Step 6: Update summary callers to the options fetcher and verify GREEN**

Use `fetchReviewQueue()` for summary and update every positional caller. Run the focused tests from Step 3 and expect all to pass.

- [ ] **Step 7: Commit the query slice**

```bash
git add frontend/src/lib/api/client.ts frontend/src/lib/api/__tests__/fetchers.test.ts frontend/src/hooks/queries/review.ts frontend/src/hooks/queries/__tests__/review.test.tsx
git commit -m "feat(web): load review queue pages incrementally"
```

---

### Task 3: Virtual Grid End-Range Loading

**Files:**
- Modify: `frontend/src/components/VirtualGrid.tsx`
- Modify: `frontend/src/components/__tests__/VirtualGrid.test.tsx`
- Modify: `frontend/src/components/ReviewGroupGrid.tsx`

**Interfaces:**
- Consumes: Task 2’s stable `fetchNextPage` callback and loading/error flags.
- Produces: `VirtualGrid.onEndReached?: () => void` and Review-grid loading/retry UI.

- [ ] **Step 1: Write a failing VirtualGrid callback test**

Mock the window virtualizer to expose the last loaded row, rerender with identical item count, then with a larger item count. Assert the callback fires once for each distinct loaded count and not on every rerender.

```ts
expect(onEndReached).toHaveBeenCalledTimes(1);
rerender(<Harness items={items} onEndReached={onEndReached} />);
expect(onEndReached).toHaveBeenCalledTimes(1);
rerender(<Harness items={[...items, 51]} onEndReached={onEndReached} />);
expect(onEndReached).toHaveBeenCalledTimes(2);
```

- [ ] **Step 2: Run the VirtualGrid test and verify RED**

Run `cd frontend && pnpm exec vitest run src/components/__tests__/VirtualGrid.test.tsx`.

Expected: TypeScript/test failure because `onEndReached` does not exist.

- [ ] **Step 3: Implement exactly-once range notification**

Add the optional callback to `VirtualGridProps`. In both container and window modes, derive the last real virtual row and call a shared hook:

```ts
function useEndReached(rowCount: number, lastVisibleRow: number, callback?: () => void) {
  const notifiedFor = useRef(-1);
  useEffect(() => {
    if (!callback || rowCount === 0 || lastVisibleRow < rowCount - 2) return;
    if (notifiedFor.current === rowCount) return;
    notifiedFor.current = rowCount;
    callback();
  }, [callback, lastVisibleRow, rowCount]);
}
```

The jsdom render-all fallback must not synthesize an end event; only actual virtualizer ranges trigger loading.

- [ ] **Step 4: Add ReviewGroupGrid loading and retry contract**

Add optional `hasMore`, `loadingMore`, `loadError`, and `onLoadMore` props. Pass `onEndReached={hasMore && !loadingMore ? onLoadMore : undefined}` and render accessible status text plus a Retry button when `loadError` is true.

- [ ] **Step 5: Run component tests and verify GREEN**

Run:

```bash
cd frontend
pnpm exec vitest run src/components/__tests__/VirtualGrid.test.tsx src/app/__tests__/Review.test.tsx
```

Expected: callback regression passes and existing Review behavior remains green.

- [ ] **Step 6: Commit the virtualization slice**

```bash
git add frontend/src/components/VirtualGrid.tsx frontend/src/components/__tests__/VirtualGrid.test.tsx frontend/src/components/ReviewGroupGrid.tsx
git commit -m "feat(web): page review grid from virtual range"
```

---

### Task 4: Queue Coordination, Boundary Navigation, and Bulk Loading

**Files:**
- Modify: `frontend/src/app/Review.tsx`
- Modify: `frontend/src/app/__tests__/Review.test.tsx`
- Modify: `frontend/src/lib/reviewSort.ts`
- Modify: `frontend/src/lib/__tests__/reviewSort.test.ts`

**Interfaces:**
- Consumes: Task 2 queue objects and Task 3 ReviewGroupGrid props.
- Produces: bounded initial load, selected global sort, first-page Fast Confirm, page-boundary navigation, and explicit full-backlog selection.

- [ ] **Step 1: Write failing landing-load and sorting tests**

Use MSW to return a first page with `next_cursor`. Assert the screen does not request page two until the grid requests more. Toggle “Best match” and assert the request contains `sort=match`; person-filtered requests must contain `suggested_person` and use their isolated queue.

- [ ] **Step 2: Write failing Fast Confirm queue-switch test**

Return a strong match only from the match queue. Click “Open evidence” and assert the Best Match button becomes pressed, the matching group expands, and no full-largest-backlog drain occurs.

- [ ] **Step 3: Write failing page-boundary navigation test**

Return one loaded item plus `next_cursor`. Open it, click Next, and assert page two is requested once and its first item becomes current. Return a 500 for page two in a second test and assert the current item and position do not advance.

- [ ] **Step 4: Write failing full-backlog Select All test**

For `?person=7`, return two cursor pages. Click Select all and assert both pages are loaded before the bar reports the combined selected count. While the second page is pending, assert bulk naming is disabled and loading text is visible.

- [ ] **Step 5: Run Review tests and verify RED**

Run `cd frontend && pnpm exec vitest run src/app/__tests__/Review.test.tsx src/lib/__tests__/reviewSort.test.ts`.

Expected: new tests fail because Review still uses one fully drained client-sorted queue.

- [ ] **Step 6: Implement stable queue selection**

Create largest, match, and person queue hooks with mutually appropriate `enabled` flags. Select the active queue using `personId` and `reviewSort`. Reset pointer/expanded state when its identity changes. Remove client `sortReviewItems`; keep `mostLikelySimilar` only for confidence filtering.

- [ ] **Step 7: Implement Fast Confirm and grid deduplication**

Derive lane items only from `matchQueue.firstPageItems`. Remove their IDs from the landing grid. In `openFastGroup`, update the queue identity ref, select `match`, set the pointer to the item’s index in `matchQueue.items`, and expand.

- [ ] **Step 8: Implement one-page advancement**

Create an async `advance` callback shared by Next and Skip. It moves locally when possible; otherwise it awaits `activeQueue.fetchNextPage()`, advances only if a successor exists, and leaves state unchanged on rejection while exposing the queue error for Retry.

- [ ] **Step 9: Implement explicit all-page selection**

Track `selectingAll` and `selectAllError`. Await `activeQueue.loadAll()`, then populate `selectedGroups` from the returned rows. Disable bulk submission until the promise settles and render retryable error copy on failure.

- [ ] **Step 10: Run Review tests and verify GREEN**

Run the command from Step 5 and expect all tests to pass.

- [ ] **Step 11: Commit the Review orchestration slice**

```bash
git add frontend/src/app/Review.tsx frontend/src/app/__tests__/Review.test.tsx frontend/src/lib/reviewSort.ts frontend/src/lib/__tests__/reviewSort.test.ts
git commit -m "feat(web): paginate review navigation and bulk selection"
```

---

### Task 5: Contract Regeneration and Full Verification

**Files:**
- Modify: `openapi.json`

**Interfaces:**
- Consumes: all prior tasks.
- Produces: merge-ready PR #64 with synchronized API contract and clean repository checks.

- [ ] **Step 1: Regenerate OpenAPI from the worktree code**

Run:

```bash
cd backend
PYTHONPATH=. /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend/.venv/bin/python scripts/export_openapi.py
```

Assert the review endpoint contains an optional `sort` enum with `largest` and `match`.

- [ ] **Step 2: Run the full backend suite**

Run:

```bash
cd backend
PYTHONPATH=. /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend/.venv/bin/pytest -q
```

Expected: exit 0. Run with normal macOS system access because loopback and CoreML tests require it.

- [ ] **Step 3: Run the full frontend suite and production build**

Run:

```bash
cd frontend
pnpm exec vitest run
pnpm build
```

Expected: all tests pass and Vite exits 0. The existing chunk-size advisory is non-blocking.

- [ ] **Step 4: Run formatting and diff checks**

Run:

```bash
cd frontend
pnpm exec biome check src
cd ..
git diff --check origin/master...HEAD
git status --short
```

Expected: no formatter errors, no whitespace errors, and only intended tracked changes.

- [ ] **Step 5: Commit generated contract and final fixes**

```bash
git add openapi.json
git commit -m "chore(api): refresh review pagination contract"
```

- [ ] **Step 6: Push and update PR #64**

```bash
git push origin perf/virtualize-review-grid
gh pr edit 64 --body-file /private/tmp/framewise-pr64-body.md
```

The PR body must summarize bounded loading, global API sorting, virtualized end loading, navigation/bulk semantics, and exact verification results. Confirm GitHub reports the PR open and mergeable.
