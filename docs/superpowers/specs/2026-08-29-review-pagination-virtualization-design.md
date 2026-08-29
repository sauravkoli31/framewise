# Review Queue Pagination and Virtualization Design

## Goal

Keep the Review screen responsive for very large identity backlogs by combining server-ordered API pagination with row virtualization. Initial page load must remain bounded while expanded previous/next navigation, Fast Confirm, person-filtered bulk selection, mutations, and undo continue to behave predictably.

## Current Problem

`GET /clusters/review` already returns 50-row cursor pages, but `useReviewQueue` automatically fetches every page. The landing grid then retains the full backlog in browser memory. PR #64 virtualizes the DOM through the existing `VirtualGrid`, which reduces mounted nodes but does not stop exhaustive network loading or client memory growth.

The current client also sorts the complete downloaded backlog for “Best match.” Once loading becomes incremental, sorting only loaded rows would produce incorrect global order. Fast Confirm similarly needs a globally ranked source rather than whichever rows happen to be loaded in the “Largest” queue.

## API Design

Extend `GET /clusters/review` with a validated `sort` query parameter:

- `largest` (default): current live-video-count descending order, then cluster size descending, then cluster ID ascending.
- `match`: top suggestion score descending, then live-video count descending, cluster size descending, and cluster ID ascending. Clusters without a suggestion sort after suggested clusters.
- `suggested_person`: preserves its existing person-match filter and score ordering. When present, it defines the ordering and the general `sort` parameter has no additional effect.

The existing opaque offset cursor and 50-row page size remain unchanged. Cursor validity is scoped by the caller’s query key: changing person or sort starts a new query from a null cursor. Mutations invalidate review queries and restart their loaded page sets from the first page, preventing offsets from being reused after the result set changes.

For `match`, suggestion scoring must cover all eligible clusters before slicing the requested page so ordering is global. Response shape remains `{items, next_cursor, total}` and OpenAPI is regenerated.

## Frontend Query Design

`useReviewQueue` becomes incremental and accepts `{person?, sort?}`. It exposes:

- flattened loaded `items` and backlog `total`;
- `hasNextPage`, `isFetchingNextPage`, and `fetchNextPage`;
- `loadAll`, which intentionally walks remaining cursors and resolves with the complete loaded list for explicit full-backlog actions.

The query key includes person and sort so differently ordered queues cannot share page data. The automatic page-draining effect is removed.

The general Review screen maintains `largest` and `match` infinite queries, enabled only when there is no person filter. The selected sort chooses the main queue; React Query shares the `match` cache between the Fast Confirm lane and the main queue when “Best match” is selected. A person-filtered query replaces both while that filter is active.

Only the first `match` page supplies Fast Confirm. Strong/likely cluster IDs from that page are removed from the currently loaded main grid to avoid duplicates. The lane is deliberately bounded to one API page; further matches remain discoverable through the “Best match” queue. Opening evidence from Fast Confirm switches the selected sort to `match` before opening the item, which gives the expanded view a correct pointer and next/previous order without downloading the largest queue to locate the item.

## Virtualized Loading and Navigation

PR #64’s `ReviewGroupGrid` continues to render through `VirtualGrid`, backed by `@tanstack/react-virtual`. `VirtualGrid` gains an optional end-range callback. It invokes the callback once per loaded item count when the last virtualized rows approach the end. Review uses this to fetch one additional page when available and displays loading/error/retry feedback below the grid.

Expanded navigation keeps an absolute pointer over loaded rows:

- Previous always moves locally when the pointer is greater than zero.
- Next moves locally when another loaded row exists.
- At the loaded boundary, Next fetches one page and advances to its first row.
- Next is enabled while either a loaded successor or a server cursor exists.
- The displayed position remains one-based against the server-provided total.

Skipped items remain session-local and can only reference rows the user has loaded. Opening a Fast Confirm item switches to its already-loaded `match` queue, so it is never injected into a differently ordered queue.

## Bulk Selection

Person-filtered “Select all” retains its current full-backlog meaning. Clicking it calls `loadAll`, shows an in-progress state, then selects every returned cluster ID. Ordinary browsing and individual selection remain incremental. Bulk assignment still sends explicit cluster IDs and versions, so the backend mutation contract does not change.

If loading a later page fails, already loaded selections remain intact and the UI offers retry. Bulk naming is disabled while “Select all” is loading to prevent submitting a partial interpretation of “all.”

## Error and Concurrency Handling

- Deduplicate concurrent end-range and navigation fetches through React Query’s `isFetchingNextPage` state.
- Do not advance the pointer if the boundary fetch fails or returns no row.
- Reset queue pages and pointer when person or sort changes.
- Identity mutations invalidate all review queue variants, the summary, and affected identity queries.
- A stale or superseded cluster continues through the existing 409 recovery path.

## Testing

Backend tests will cover default ordering, global match ordering across page boundaries, cursor continuation for each sort, invalid sort validation, person-filter precedence, response totals, and bounded page output.

Frontend tests will prove:

- the hook fetches only the first page initially;
- end-range loading fetches exactly one next page and does not duplicate requests;
- Next loads and advances across a page boundary;
- sort/person changes use isolated query keys and reset navigation;
- Fast Confirm uses the bounded match page and the main grid deduplicates it;
- explicit “Select all” loads all remaining person-filtered pages before selection;
- loading failures preserve loaded rows and expose retry;
- existing selection, naming, skip, undo, keyboard, and review-grid behavior remains green.

The full backend suite, frontend suite, frontend production build, and OpenAPI drift check must pass before PR #64 is updated.

## Non-Goals

- Replacing the existing offset cursor with keyset pagination.
- Changing the 50-row server page size.
- Adding server-side bulk assignment by filter.
- Persisting skipped items between browser sessions.
- Materializing or caching suggestion scores in the database.
