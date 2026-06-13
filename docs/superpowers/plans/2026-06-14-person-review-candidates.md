# Person Review Candidates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** From a person's Library view, surface a banner when there are unreviewed face groups that are likely that person, with a CTA into a review queue scoped to just those candidates.

**Architecture:** Extend the existing `GET /clusters/review` endpoint with an optional `suggested_person` filter (top-match at strong/likely confidence, ordered by score). The frontend `useReviewQueue` hook gains an optional `person` arg (distinct cache key); a new `PersonReviewBanner` in Library and a filter chip on the Review page both read that one shared query.

**Tech Stack:** FastAPI + SQLAlchemy + the existing `cluster_suggestions` (backend, pytest/TestClient); React + react-query + react-router (frontend, vitest + MSW).

**Spec:** `docs/superpowers/specs/2026-06-14-person-review-candidates-design.md`

**Commands:** backend tests `cd backend && .venv/bin/pytest <path> -v`; frontend `cd frontend && npx vitest run <path>` and typecheck/build `cd frontend && npm run build`.

---

## File Structure

- **Modify** `backend/framewise/api/routers/faces.py` — add `suggested_person` param + filtered branch to `review_list`.
- **Create** `backend/tests/test_api_review_person_filter.py` — backend filter tests.
- **Modify** `frontend/src/lib/api/client.ts` — `fetchReviewQueue` accepts `suggestedPerson`.
- **Modify** `frontend/src/hooks/queries/review.ts` — `useReviewQueue(person?)`.
- **Create** `frontend/src/components/PersonReviewBanner.tsx` — the Library banner.
- **Modify** `frontend/src/app/Library.tsx` — render the banner when exactly one person is selected.
- **Modify** `frontend/src/app/Review.tsx` — read `?person=`, pass to the hook, render the filter chip.
- **Create** `frontend/src/components/__tests__/PersonReviewBanner.test.tsx` — banner tests.
- **Modify** `frontend/src/app/__tests__/Review.test.tsx` (create if absent) — filter-chip test.

---

## Task 1: Backend — `suggested_person` filter on `/clusters/review`

**Files:**
- Modify: `backend/framewise/api/routers/faces.py:70-100` (the `review_list` handler)
- Test: `backend/tests/test_api_review_person_filter.py`

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_api_review_person_filter.py`:

```python
import numpy as np
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import (Base, Source, Video, DetectionFrame, Face,
                                 FaceCluster, Person)
from framewise.db.session import make_session_factory
from framewise.contracts.embeddings import pack_embedding, l2_normalize


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _unit(*, x0: float) -> np.ndarray:
    """Unit 512-vec whose cosine with the [1,0,...] basis vector is x0."""
    v = np.zeros(512, dtype=np.float32); v[0] = x0
    if x0 < 1.0:
        v[1] = float(np.sqrt(max(0.0, 1.0 - x0 * x0)))
    return l2_normalize(v)


def _seed(eng):
    """Mom (confirmed) + three unreviewed clusters: a strong Mom match, a
    'possible' Mom match (cosine 0.35, below the likely line), and an unrelated
    cluster. Returns (mom_id, strong_cid, possible_cid, other_cid)."""
    mom_v = _unit(x0=1.0)
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        mom = Person(name="Mom"); s.add(mom); s.flush()
        # Confirmed: locked faces assigned to Mom.
        for i in range(3):
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9,
                       crop_sha=f"{i:064d}", embedding=pack_embedding(mom_v), quality_flags=0,
                       aligned=True, person_id=mom.id, locked=True))
        s.flush()
        def add_cluster(centroid, det_start):
            c = FaceCluster(size=1, status="unreviewed", version=1,
                            centroid=pack_embedding(centroid)); s.add(c); s.flush()
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=det_start, bbox="[]", det_score=0.9,
                       crop_sha=f"{det_start:064d}", embedding=pack_embedding(centroid),
                       quality_flags=0, aligned=True, cluster_id=c.id)); s.flush()
            return c.id
        strong_cid   = add_cluster(_unit(x0=1.0),  10)   # cosine 1.0   -> strong
        possible_cid = add_cluster(_unit(x0=0.35), 20)   # cosine 0.35  -> possible
        other_cid    = add_cluster(_unit(x0=0.0),  30)   # cosine 0.0   -> no match
        s.commit()
        return mom.id, strong_cid, possible_cid, other_cid


def test_filter_returns_only_strong_likely_top_matches(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        mom_id, strong_cid, possible_cid, other_cid = _seed(eng)
        data = client.get(f"/api/clusters/review?suggested_person={mom_id}").json()["data"]
        cids = [it["cluster_id"] for it in data["items"]]
        assert cids == [strong_cid]                 # only the strong match
        assert possible_cid not in cids             # 'possible' excluded
        assert other_cid not in cids                # non-match excluded
        assert data["total"] == 1
    finally:
        get_engine.cache_clear()


def test_unfiltered_review_unchanged(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        _seed(eng)
        data = client.get("/api/clusters/review").json()["data"]
        assert data["total"] == 3                   # all three unreviewed clusters
        assert len(data["items"]) == 3
    finally:
        get_engine.cache_clear()


def test_filter_unknown_person_is_empty(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        _seed(eng)
        r = client.get("/api/clusters/review?suggested_person=999999")
        assert r.status_code == 200
        data = r.json()["data"]
        assert data["items"] == [] and data["total"] == 0
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && .venv/bin/pytest tests/test_api_review_person_filter.py -v`
Expected: `test_filter_returns_only_strong_likely_top_matches` and `test_filter_unknown_person_is_empty` FAIL (the param is ignored today, so they return all 3 / unfiltered). `test_unfiltered_review_unchanged` may already PASS.

- [ ] **Step 3: Implement the filtered branch**

Replace the `review_list` handler body (`backend/framewise/api/routers/faces.py:73-100`) with:

```python
def review_list(cursor: str | None = None, suggested_person: int | None = None):
    off = _safe_decode_cursor(cursor)
    with make_session_factory(get_engine())() as s:
        # Deferred import: cluster_suggestions pulls faces.core -> sklearn, which
        # the base/Docker image lacks. Importing at call time keeps the API
        # booting ml-free (phase0 docker-smoke/egress invariant).
        from framewise.faces.suggest import cluster_suggestions
        if suggested_person is None:
            rows = s.scalars(
                select(FaceCluster).where(FaceCluster.status == "unreviewed")
                .order_by(FaceCluster.size.desc(), FaceCluster.id)
                .offset(off).limit(PAGE + 1)).all()
            page = rows[:PAGE]
            sugg = cluster_suggestions(s, [c.id for c in page])
            has_more = len(rows) > PAGE
            total = s.scalar(
                select(func.count()).select_from(FaceCluster)
                .where(FaceCluster.status == "unreviewed")) or 0
        else:
            # The candidate test (top match is this person at strong/likely) is on
            # a COMPUTED suggestion, not a column, so it can't be expressed in SQL.
            # Score every unreviewed cluster, keep the matches, order by score
            # desc, then page in memory.
            all_clusters = s.scalars(
                select(FaceCluster).where(FaceCluster.status == "unreviewed")
                .order_by(FaceCluster.id)).all()
            sugg = cluster_suggestions(s, [c.id for c in all_clusters])

            def _match_score(cid: int):
                top = (sugg.get(cid) or [None])[0]
                if top and top["person_id"] == suggested_person \
                        and top["confidence"] in ("strong", "likely"):
                    return top["score"]
                return None

            scored = [(c, sc) for c in all_clusters
                      if (sc := _match_score(c.id)) is not None]
            scored.sort(key=lambda t: (-t[1], t[0].id))   # score desc, id asc
            total = len(scored)
            page = [c for c, _ in scored[off:off + PAGE]]
            has_more = off + PAGE < total
        items = []
        for c in page:
            vids = s.scalar(select(func.count(func.distinct(Face.video_id)))
                            .where(Face.cluster_id == c.id)) or 0
            items.append({"cluster_id": c.id, "version": c.version, "size": c.size,
                          "status": c.status, "hero_sha": c.hero_sha, "videos": vids,
                          "sample_crops": _sample_crops(s, c),
                          "suggestions": sugg.get(c.id, [])})
        nxt = encode_cursor(off + PAGE) if has_more else None
    return ok({"items": items, "next_cursor": nxt, "total": total})
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && .venv/bin/pytest tests/test_api_review_person_filter.py tests/test_api_review_suggestions.py tests/test_api_review_samples.py -v`
Expected: PASS (new filter tests + existing review tests still green).

- [ ] **Step 5: Run the full backend suite**

Run: `cd backend && .venv/bin/pytest -q`
Expected: all pass (no regression).

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/api/routers/faces.py backend/tests/test_api_review_person_filter.py
git commit -m "feat(api): /clusters/review?suggested_person filter (top strong/likely match)"
```

---

## Task 2: Frontend — `fetchReviewQueue` + `useReviewQueue(person?)`

**Files:**
- Modify: `frontend/src/lib/api/client.ts:101-104` (`fetchReviewQueue`)
- Modify: `frontend/src/hooks/queries/review.ts:39-61` (`useReviewQueue`)
- Test: `frontend/src/hooks/queries/__tests__/review.test.tsx` (create)

- [ ] **Step 1: Write the failing test**

Create `frontend/src/hooks/queries/__tests__/review.test.tsx`:

```tsx
import type { ReactNode } from "react";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";
import { server } from "../../../mocks/server";
import { useReviewQueue } from "../review";

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

test("useReviewQueue passes suggested_person to the API and returns its total", async () => {
  let seenUrl = "";
  server.use(http.get("*/api/clusters/review", ({ request }) => {
    seenUrl = request.url;
    return HttpResponse.json({ ok: true, data: { items: [], next_cursor: null, total: 4 } });
  }));
  const { result } = renderHook(() => useReviewQueue(7), { wrapper });
  await waitFor(() => expect(result.current.total).toBe(4));
  expect(seenUrl).toContain("suggested_person=7");
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npx vitest run src/hooks/queries/__tests__/review.test.tsx`
Expected: FAIL — `useReviewQueue` takes no args today, so `suggested_person=7` is never sent.

- [ ] **Step 3: Update `fetchReviewQueue`**

Replace `frontend/src/lib/api/client.ts:101-104` with:

```ts
export function fetchReviewQueue(cursor?: string | null, suggestedPerson?: number) {
  const p = new URLSearchParams();
  if (cursor) p.set("cursor", cursor);
  if (suggestedPerson != null) p.set("suggested_person", String(suggestedPerson));
  const q = p.toString();
  return apiGet<ReviewQueueResponse>(`/clusters/review${q ? `?${q}` : ""}`);
}
```

- [ ] **Step 4: Update `useReviewQueue`**

Replace the `useReviewQueue` signature + body (`frontend/src/hooks/queries/review.ts:39-61`) with:

```ts
export function useReviewQueue(person?: number): {
  items: ClusterReviewItem[];
  total: number;
  isLoading: boolean;
} {
  const queueQ = useInfiniteQuery({
    queryKey: person != null ? [...reviewKeys.queue, { person }] : reviewKeys.queue,
    queryFn: ({ pageParam }) => fetchReviewQueue(pageParam, person),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
  const { fetchNextPage, hasNextPage, isFetchingNextPage } = queueQ;
  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);

  const items: ClusterReviewItem[] = useMemo(
    () => queueQ.data?.pages.flatMap((p) => p.items) ?? [],
    [queueQ.data],
  );
  const total = queueQ.data?.pages[0]?.total ?? items.length;
  return { items, total, isLoading: queueQ.isLoading };
}
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd frontend && npx vitest run src/hooks/queries/__tests__/review.test.tsx`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/lib/api/client.ts frontend/src/hooks/queries/review.ts frontend/src/hooks/queries/__tests__/review.test.tsx
git commit -m "feat(web): useReviewQueue(person) — optional suggested_person filter"
```

---

## Task 3: Frontend — `PersonReviewBanner` + Library wiring

**Files:**
- Create: `frontend/src/components/PersonReviewBanner.tsx`
- Modify: `frontend/src/app/Library.tsx:82-89` (render the banner)
- Test: `frontend/src/components/__tests__/PersonReviewBanner.test.tsx`

- [ ] **Step 1: Write the failing tests**

Create `frontend/src/components/__tests__/PersonReviewBanner.test.tsx`:

```tsx
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";
import { server } from "../../mocks/server";
import { PersonReviewBanner } from "../PersonReviewBanner";

function renderBanner(personId: number) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <PersonReviewBanner personId={personId} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

test("shows count, name, and a CTA to the filtered review when candidates exist", async () => {
  server.use(
    http.get("*/api/people", () =>
      HttpResponse.json({ ok: true, data: { items: [
        { id: 3, name: "Mom", cover_face_id: null, cover_crop_sha: null, video_count: 5 }] } })),
    http.get("*/api/clusters/review", () =>
      HttpResponse.json({ ok: true, data: { items: [], next_cursor: null, total: 2 } })),
  );
  renderBanner(3);
  const banner = await screen.findByTestId("person-review-banner");
  expect(banner).toHaveTextContent("2 more face groups look like Mom");
  expect(screen.getByRole("link", { name: /review them/i })).toHaveAttribute("href", "/review?person=3");
});

test("renders nothing when there are no candidates", async () => {
  server.use(
    http.get("*/api/people", () =>
      HttpResponse.json({ ok: true, data: { items: [
        { id: 3, name: "Mom", cover_face_id: null, cover_crop_sha: null, video_count: 5 }] } })),
    http.get("*/api/clusters/review", () =>
      HttpResponse.json({ ok: true, data: { items: [], next_cursor: null, total: 0 } })),
  );
  const { container } = renderBanner(3);
  // give the query a tick; banner must stay absent
  await new Promise((r) => setTimeout(r, 20));
  expect(screen.queryByTestId("person-review-banner")).not.toBeInTheDocument();
  expect(container).toBeTruthy();
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd frontend && npx vitest run src/components/__tests__/PersonReviewBanner.test.tsx`
Expected: FAIL — `PersonReviewBanner` does not exist.

- [ ] **Step 3: Create the component**

Create `frontend/src/components/PersonReviewBanner.tsx`:

```tsx
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { usePeople } from "../hooks/queries/people";
import { useReviewQueue } from "../hooks/queries/review";

/** Shown in Library when a single person is selected: nudges the user to review
 *  unreviewed face groups that are likely the same person. Renders nothing
 *  while loading or when there are no candidates. */
export function PersonReviewBanner({ personId }: { personId: number }) {
  const { total, isLoading } = useReviewQueue(personId);
  const { data } = usePeople();
  if (isLoading || total <= 0) return null;
  const name = data?.items.find((p) => p.id === personId)?.name ?? "this person";
  return (
    <div
      data-testid="person-review-banner"
      className="flex items-center justify-between gap-3 rounded-lg border bg-card px-4 py-3"
    >
      <span className="text-sm">
        {total} more face group{total === 1 ? "" : "s"} look like {name}.
      </span>
      <Button asChild variant="link" size="sm" className="shrink-0 text-primary">
        <Link to={`/review?person=${personId}`}>Review them →</Link>
      </Button>
    </div>
  );
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd frontend && npx vitest run src/components/__tests__/PersonReviewBanner.test.tsx`
Expected: PASS.

- [ ] **Step 5: Wire into Library (single person only)**

In `frontend/src/app/Library.tsx`, add the import near the other component imports (after line 7):

```tsx
import { PersonReviewBanner } from "../components/PersonReviewBanner";
```

Then, in the returned JSX, insert the banner between `<PeopleStrip .../>` and `<VideoResults .../>` (after line 87):

```tsx
      {filters.people?.length === 1 && !filters.clusters?.length && (
        <PersonReviewBanner personId={filters.people[0]} />
      )}
```

- [ ] **Step 6: Write a Library gating test**

Append to `frontend/src/app/__tests__/Library.test.tsx` (create the file if it does not exist; if it exists, add only the two tests and reuse its existing `renderLibrary` helper):

```tsx
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";
import { server } from "../../mocks/server";
import { Library } from "../Library";

function renderLibrary(initial: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter([{ path: "/library", element: <Library /> }], { initialEntries: [initial] });
  return render(<QueryClientProvider client={qc}><RouterProvider router={r} /></QueryClientProvider>);
}

test("Library shows the person-review banner for a single selected person", async () => {
  server.use(
    http.get("*/api/people", () =>
      HttpResponse.json({ ok: true, data: { items: [
        { id: 3, name: "Mom", cover_face_id: null, cover_crop_sha: null, video_count: 5 }] } })),
    http.get("*/api/clusters/review", () =>
      HttpResponse.json({ ok: true, data: { items: [], next_cursor: null, total: 2 } })),
  );
  renderLibrary("/library?people=3");
  expect(await screen.findByTestId("person-review-banner")).toBeInTheDocument();
});

test("Library hides the person-review banner when two people are selected", async () => {
  server.use(
    http.get("*/api/clusters/review", () =>
      HttpResponse.json({ ok: true, data: { items: [], next_cursor: null, total: 2 } })),
  );
  renderLibrary("/library?people=3,4");
  await screen.findByTestId("library");
  expect(screen.queryByTestId("person-review-banner")).not.toBeInTheDocument();
});
```

- [ ] **Step 7: Run the tests**

Run: `cd frontend && npx vitest run src/components/__tests__/PersonReviewBanner.test.tsx src/app/__tests__/Library.test.tsx`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add frontend/src/components/PersonReviewBanner.tsx frontend/src/components/__tests__/PersonReviewBanner.test.tsx frontend/src/app/Library.tsx frontend/src/app/__tests__/Library.test.tsx
git commit -m "feat(web): Library banner — review more groups like the selected person"
```

---

## Task 4: Frontend — Review page `?person=` filter + chip

**Files:**
- Modify: `frontend/src/app/Review.tsx` (read `?person=`, pass to hook, render chip)
- Test: `frontend/src/app/__tests__/Review.test.tsx` (create if absent)

- [ ] **Step 1: Write the failing test**

Create `frontend/src/app/__tests__/Review.test.tsx` (if it already exists, add this test only):

```tsx
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";
import { server } from "../../mocks/server";
import { Review } from "../Review";

function renderReview(initial: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter([{ path: "/review", element: <Review /> }], { initialEntries: [initial] });
  return render(<QueryClientProvider client={qc}><RouterProvider router={r} /></QueryClientProvider>);
}

test("review page with ?person filters the queue and shows a clearable chip", async () => {
  let seenUrl = "";
  server.use(
    http.get("*/api/people", () =>
      HttpResponse.json({ ok: true, data: { items: [
        { id: 3, name: "Mom", cover_face_id: null, cover_crop_sha: null, video_count: 5 }] } })),
    http.get("*/api/clusters/review", ({ request }) => {
      seenUrl = request.url;
      return HttpResponse.json({ ok: true, data: { items: [], next_cursor: null, total: 0 } });
    }),
  );
  renderReview("/review?person=3");
  const chip = await screen.findByTestId("review-person-filter");
  expect(chip).toHaveTextContent("Mom");
  expect(seenUrl).toContain("suggested_person=3");
  // the clear control returns to the unfiltered review
  expect(screen.getByRole("link", { name: /clear/i })).toHaveAttribute("href", "/review");
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npx vitest run src/app/__tests__/Review.test.tsx`
Expected: FAIL — no `review-person-filter` chip and `suggested_person` is not sent.

- [ ] **Step 3: Read `?person=` and pass it to the hook**

In `frontend/src/app/Review.tsx`, add `useSearchParams` to the existing `react-router-dom` usage. At the top of the file add the import:

```tsx
import { Link, useSearchParams } from "react-router-dom";
```

Inside `Review()`, just before the `useReviewQueue()` call (line 40), add:

```tsx
  const [searchParams] = useSearchParams();
  const personParam = searchParams.get("person");
  const personId = personParam != null && Number.isFinite(Number(personParam))
    ? Number(personParam) : undefined;
```

Change the queue call (line 40) from:

```tsx
  const { items, total, isLoading: queueLoading } = useReviewQueue();
```

to:

```tsx
  const { items, total, isLoading: queueLoading } = useReviewQueue(personId);
```

- [ ] **Step 4: Render the filter chip**

`usePeople()` is already called in `Review()` as `const { data: people } = usePeople();` (line 60). In the landing header block, replace the heading row (`frontend/src/app/Review.tsx:273-278`) with:

```tsx
          <div className="flex items-baseline justify-between gap-3">
            <div className="flex items-baseline gap-3">
              <h1 className="font-display text-xl font-bold tracking-tight">Who is this?</h1>
              {personId != null && (
                <span data-testid="review-person-filter"
                  className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[13px]">
                  Likely: {people?.items.find((p) => p.id === personId)?.name ?? `#${personId}`}
                  <Link to="/review" aria-label="Clear person filter" className="opacity-60 hover:opacity-100">✕</Link>
                </span>
              )}
            </div>
            <span className="text-meta">
              {total} group{total === 1 ? "" : "s"} to review
            </span>
          </div>
```

Note: `Link` is now imported (Step 3). Verify `people?.items` is the correct shape — `usePeople` returns `{ items: Person[] }` (see `frontend/src/lib/api/client.ts` `fetchPeople`).

- [ ] **Step 5: Run the test to verify it passes**

Run: `cd frontend && npx vitest run src/app/__tests__/Review.test.tsx`
Expected: PASS.

- [ ] **Step 6: Typecheck + full frontend suite**

Run: `cd frontend && npm run build && npx vitest run`
Expected: build succeeds; all tests pass.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/app/Review.tsx frontend/src/app/__tests__/Review.test.tsx
git commit -m "feat(web): Review page ?person filter + clearable chip"
```

---

## Final verification

- [ ] **Backend:** `cd backend && .venv/bin/pytest -q` — all pass.
- [ ] **Frontend:** `cd frontend && npm run build && npx vitest run` — build + all tests pass.
- [ ] **Manual smoke (optional):** rebuild SPA, hard-refresh, open People → click a person → Library shows the banner (if that person has strong/likely candidates) → CTA opens `/review?person=<id>` with the chip and a filtered queue.

---

## Self-review notes

- **Spec coverage:** candidate definition (Task 1 filter: top match, strong/likely), backend endpoint (Task 1), shared query (Task 2), Library banner with single-person gating (Task 3), filtered Review page + chip (Task 4), score-desc ordering (Task 1 `scored.sort`), unchanged unfiltered behavior + intact `total` for existing callers (Task 1 `suggested_person is None` branch + `test_unfiltered_review_unchanged`). All covered.
- **Type consistency:** `useReviewQueue(person?: number)`, `fetchReviewQueue(cursor?, suggestedPerson?)`, `suggested_person` query param, and `person` URL param are used consistently across tasks. `Person` shape (`id`, `name`, `cover_face_id`, `cover_crop_sha`, `video_count`) matches `frontend/src/lib/api/models.ts`.
- **No placeholders:** every code/test step is complete and runnable.
