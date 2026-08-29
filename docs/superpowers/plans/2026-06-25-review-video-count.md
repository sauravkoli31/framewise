# Review: Show Video-Count, Not Face-Count — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In the cluster-review UI, surface each group's distinct **video count** as the headline metric instead of its face count.

**Architecture:** The backend `/clusters/review` endpoint already returns `videos` = `COUNT(DISTINCT Face.video_id)` per cluster, and `ClusterReviewItem.videos` already exists in the frontend types. The work is (1) a regression test locking that backend contract, and (2) swapping the two frontend surfaces that still print "N faces" — the review-grid tile badge and the skipped-group nav menu — to print "N videos". The face thumbnails and selection mechanics are untouched.

**Tech Stack:** FastAPI + SQLAlchemy (backend, pytest); React 19 + TypeScript + Vite + Vitest + Testing Library + MSW (frontend).

## Global Constraints

- Surfaced metric copy is compact: `"N videos"` / `"1 video"` (singular at 1). Verbatim format in the skipped nav: `Group {position} · {N} video[s]`.
- Out of scope (do NOT change): the People page (already shows `video_count`), the expanded view's `ReviewToolbar` selection count (face-selection mechanics, not a headline), the `reviewSort` "Largest" ordering (orders by `size`; ordering, not a surfaced count), and `HeroCard.tsx` (no consumers — dead code).
- Backend `videos` field already exists and is correct — no backend production code change; add the missing test only.
- TDD: write the failing test, watch it fail, then implement. Commit per task.

## Reconciliation with the spec

The approved spec (`docs/superpowers/specs/2026-06-25-review-video-count-design.md`) assumed the backend needed a new `video_count` field and that the headline count lived in `Review.tsx`. Ground truth differs, so this plan targets the real code:

- The backend already returns the count under the key **`videos`** (`backend/framewise/api/routers/faces.py:124`), and `frontend/src/lib/api/models.ts:80` already types it (`videos: number`). We keep the existing `videos` name (DRY) rather than adding a redundant `video_count`.
- The per-group face-count headline actually renders in `ReviewGroupGrid` → `CandidateTile` (the tile badge, hardcoded "faces") and in `ReviewNav`'s skipped menu — not in `Review.tsx`'s body. Tasks 2–3 target those.
- The expanded review view already centers videos ("Seen in N videos"), so it needs no change.

---

### Task 1: Backend — regression-lock the distinct video count

The `videos` field already works; it just has no test. This task adds a characterization test (TDD's "existing code has no tests → add a test for it" case). The meaningful assertion is **distinct-vs-total**: a cluster of 3 faces spread across 2 videos must report `videos == 2`, `size == 3`. A naive face-count implementation would fail this.

**Files:**
- Test: `backend/tests/test_api_clusters.py` (append one test; reuse the existing `_client` helper and imports already at the top of the file)

**Interfaces:**
- Consumes: `GET /api/clusters/review` → `{"data": {"items": [{cluster_id, size, videos, ...}]}}`
- Produces: nothing consumed by later tasks (test only)

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_api_clusters.py` (the module already imports `np`, `get_engine`, `Base, Source, Video, DetectionFrame, Face, Person, FaceCluster`, `pack_embedding`, `l2_normalize`, and defines `_client`):

```python
def test_review_item_reports_distinct_video_count(monkeypatch, tmp_path):
    """`videos` is the count of DISTINCT videos a cluster's faces appear in,
    not the face count: 3 faces spread across 2 videos -> videos=2, size=3."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        from framewise.db.session import make_session_factory
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a")
            v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b")
            s.add(v1); s.add(v2); s.flush()
            f1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a" * 64)
            f2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b" * 64)
            s.add(f1); s.add(f2); s.flush()
            p = Person(name="P"); s.add(p); s.flush()
            c = FaceCluster(person_id=p.id, size=3, status="unreviewed", version=1)
            s.add(c); s.flush()
            e = l2_normalize(np.array([1.0] + [0.0] * 511, dtype=np.float32))
            # 2 faces in v1, 1 face in v2 -> 3 faces across 2 distinct videos
            for vid, fr, di in [(v1.id, f1.id, 0), (v1.id, f1.id, 1), (v2.id, f2.id, 0)]:
                s.add(Face(video_id=vid, frame_id=fr, det_index=di, bbox="[]",
                           det_score=0.9, crop_sha=f"{(vid * 10 + di):064d}",
                           embedding=pack_embedding(e), quality_flags=0,
                           aligned=True, person_id=p.id, cluster_id=c.id))
            s.commit()
            cid = c.id
        item = next(it for it in client.get("/api/clusters/review").json()["data"]["items"]
                    if it["cluster_id"] == cid)
        assert item["videos"] == 2
        assert item["size"] == 3
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 2: Run the test**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_api_clusters.py::test_review_item_reports_distinct_video_count -q`
Expected: PASS (characterizes the existing implementation). `tests/conftest.py` auto-redirects to a throwaway retired embedded database, so the live Postgres in `backend/.env` is never touched.

If it FAILS asserting `videos`: the endpoint regressed — fix `faces.py` so the review item's `videos` is `COUNT(DISTINCT Face.video_id)` for the cluster, then re-run.

- [ ] **Step 3: Commit**

```bash
git add backend/tests/test_api_clusters.py
git commit -m "test(review): lock distinct video_count in the review queue payload"
```

---

### Task 2: Frontend — review-grid tile surfaces the video count

The landing grid's tiles render via `ReviewGroupGrid` → `CandidateTile`. `CandidateTile`'s count badge hard-codes the word "face"; it is also used by `ReviewMatchesModal` where "faces" is correct. So we make the badge noun configurable (default `"face"`, so other callers are unchanged), then have the review tile pass the **video** count.

**Files:**
- Modify: `frontend/src/components/CandidateTile.tsx`
- Modify: `frontend/src/components/__tests__/CandidateTile.test.tsx`
- Modify: `frontend/src/components/ReviewGroupGrid.tsx`
- Modify (test): `frontend/src/app/__tests__/Review.test.tsx`

**Interfaces:**
- Consumes: `ClusterReviewItem.videos: number` (already in `models.ts`)
- Produces: `CandidateTile` gains optional prop `countNoun?: string` (default `"face"`); review tiles render `"{videos} video[s]"` and no face count.

- [ ] **Step 1: Write the failing tests**

(a) In `frontend/src/components/__tests__/CandidateTile.test.tsx`, append (file already imports `render, screen` from Testing Library, `test, expect, vi` from vitest, and `CandidateTile`):

```tsx
test("count badge uses the provided noun (countNoun='video')", () => {
  render(
    <CandidateTile
      imgSha="aabbcc"
      count={3}
      countNoun="video"
      selected={false}
      onToggle={vi.fn()}
    />,
  );
  expect(screen.getByText("3 videos")).toBeInTheDocument();
});

test("count badge defaults to the 'face' noun", () => {
  render(
    <CandidateTile
      imgSha="aabbcc"
      count={1}
      selected={false}
      onToggle={vi.fn()}
    />,
  );
  expect(screen.getByText("1 face")).toBeInTheDocument();
});
```

(b) In `frontend/src/app/__tests__/Review.test.tsx`, extend the `queueOf` helper to carry a per-cluster `videos`, then rewrite the badge test.

First, edit the `queueOf` signature and the mapped item. Change the cluster arg type to add `videos?: number`:

```tsx
function queueOf(
  ...clusters: Array<{
    id: number;
    version?: number;
    size?: number;
    videos?: number;
    hero?: string | null;
    sample?: string;
  }>
) {
```

and change the mapped item's `videos: 1,` line to:

```tsx
          videos: c.videos ?? 1,
```

Then replace the existing test `test("each tile shows a faces · videos badge", ...)` (the block asserting `"4 faces · 1 video"` / `"9 faces · 1 video"`) with:

```tsx
test("each tile shows the video count, not the face count", async () => {
  server.use(queueOf({ id: 1, size: 4, videos: 3 }, { id: 2, size: 9, videos: 1 }));
  renderReview();
  const grid = await screen.findByTestId("review-grid");
  const tiles = within(grid).getAllByTestId("review-tile");
  expect(tiles[0]).toHaveTextContent("3 videos");
  expect(tiles[0]).not.toHaveTextContent("face");
  expect(tiles[1]).toHaveTextContent("1 video");
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd frontend && pnpm exec vitest run src/components/__tests__/CandidateTile.test.tsx src/app/__tests__/Review.test.tsx`
Expected: FAIL — the CandidateTile `countNoun='video'` test fails ("3 videos" not found; badge prints "3 faces"); the Review badge test fails ("3 videos" not found / textContent still contains "face").

- [ ] **Step 3: Add the `countNoun` prop to `CandidateTile`**

In `frontend/src/components/CandidateTile.tsx`:

Add to `CandidateTileProps` (right after the `count` field):

```tsx
  /** Noun for the count badge: "face" -> "7 faces", "video" -> "7 videos".
   *  Defaults to "face" so existing callers are unchanged. */
  countNoun?: string;
```

Add `countNoun = "face",` to the destructured params (next to `count,`).

Change the `<img>` alt from:

```tsx
          alt={`Candidate face — ${count} face${count === 1 ? "" : "s"}`}
```

to:

```tsx
          alt={`Candidate face — ${count} ${countNoun}${count === 1 ? "" : "s"}`}
```

Change the count Badge body from:

```tsx
          {count} face{count === 1 ? "" : "s"}
```

to:

```tsx
          {count} {countNoun}{count === 1 ? "" : "s"}
```

- [ ] **Step 4: Point the review tile at the video count**

In `frontend/src/components/ReviewGroupGrid.tsx`, inside `ReviewGroupTile`:

Replace the `countLabel` comment + const (the two lines computing `${item.size} face... · ${item.videos} video...`) with:

```tsx
  // The tile's headline metric is the number of distinct videos this group is
  // seen in — faces are the selection mechanism, not the metric users care about.
```

Then change the `<CandidateTile .../>` props: set `count` to videos, add `countNoun`, remove the `label`, and rewrite the `aria-label`. The call becomes:

```tsx
      <CandidateTile
        imgSha={imgSha}
        kind={item.hero_sha ? "hero_crops" : "crops"}
        count={item.videos}
        countNoun="video"
        selected={false}
        onToggle={() => onOpen(item.cluster_id)}
        aria-label={`Review group seen in ${item.videos} video${item.videos === 1 ? "" : "s"}`}
        data-testid="review-tile"
        disabled={disabled}
      />
```

(The `label={countLabel}` line is removed — the bottom badge now carries the video count, so the top-left duplicate is gone.)

- [ ] **Step 5: Run the tests to verify they pass**

Run: `cd frontend && pnpm exec vitest run src/components/__tests__/CandidateTile.test.tsx src/app/__tests__/Review.test.tsx`
Expected: PASS (including the unrelated existing tests in both files — the skipped-menu test at `Review.test.tsx:710` still matches by `/group 1/i`).

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/CandidateTile.tsx frontend/src/components/__tests__/CandidateTile.test.tsx frontend/src/components/ReviewGroupGrid.tsx frontend/src/app/__tests__/Review.test.tsx
git commit -m "feat(review): review grid tiles show distinct video count, not faces"
```

---

### Task 3: Frontend — skipped-group nav surfaces the video count

`ReviewNav`'s "Skipped ▾" menu labels each entry `Group {position} · {size} faces`. Swap it to videos. `SkippedItem` is a frontend-only shape defined in `ReviewNav.tsx` and built in `Review.tsx`, so both change together. There is no existing `ReviewNav` test — add one.

**Files:**
- Create: `frontend/src/components/__tests__/ReviewNav.test.tsx`
- Modify: `frontend/src/components/ReviewNav.tsx`
- Modify: `frontend/src/app/Review.tsx`

**Interfaces:**
- Consumes: `ClusterReviewItem.videos` (Review.tsx maps it into each `SkippedItem`)
- Produces: `SkippedItem` shape becomes `{ cluster_id: number; position: number; videos: number }` (the `size` field is replaced by `videos`).

- [ ] **Step 1: Write the failing test**

Create `frontend/src/components/__tests__/ReviewNav.test.tsx`:

```tsx
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { ReviewNav, type SkippedItem } from "../ReviewNav";

const noop = () => {};

function renderNav(skipped: SkippedItem[]) {
  return render(
    <ReviewNav
      position={1}
      total={5}
      canPrev={false}
      canNext={true}
      onPrev={noop}
      onNext={noop}
      skipped={skipped}
      onJump={noop}
    />,
  );
}

test("skipped menu labels each group by its video count, not faces", () => {
  renderNav([{ cluster_id: 7, position: 3, videos: 2 }]);
  fireEvent.click(screen.getByRole("button", { name: /skipped/i }));
  const item = screen.getByRole("menuitem");
  expect(item).toHaveTextContent("Group 3 · 2 videos");
  expect(item).not.toHaveTextContent("face");
});

test("singular video count reads '1 video'", () => {
  renderNav([{ cluster_id: 8, position: 1, videos: 1 }]);
  fireEvent.click(screen.getByRole("button", { name: /skipped/i }));
  expect(screen.getByRole("menuitem")).toHaveTextContent("Group 1 · 1 video");
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd frontend && pnpm exec vitest run src/components/__tests__/ReviewNav.test.tsx`
Expected: FAIL — TypeScript/runtime error because `SkippedItem` has no `videos` field, and the menu renders "faces".

- [ ] **Step 3: Update `ReviewNav`**

In `frontend/src/components/ReviewNav.tsx`:

Replace the `SkippedItem` interface:

```tsx
/** Minimal shape ReviewNav needs to label a skipped cluster in the jump menu. */
export interface SkippedItem {
  cluster_id: number;
  /** Position (1-based) shown in the menu, e.g. "Group 3 · 2 videos". */
  position: number;
  /** Distinct videos this group is seen in (the surfaced metric). */
  videos: number;
}
```

Change the menu-item label line from:

```tsx
                    Group {s.position} · {s.size} faces
```

to:

```tsx
                    Group {s.position} · {s.videos} video{s.videos === 1 ? "" : "s"}
```

- [ ] **Step 4: Update the `skippedItems` builder in `Review.tsx`**

In `frontend/src/app/Review.tsx`, in the `skippedItems` memo, change the mapped object from `size: it.size` to `videos: it.videos`:

```tsx
        .map(({ it, i }) => ({
          cluster_id: it.cluster_id,
          position: i + 1,
          videos: it.videos,
        })),
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `cd frontend && pnpm exec vitest run src/components/__tests__/ReviewNav.test.tsx src/app/__tests__/Review.test.tsx`
Expected: PASS (the existing `Review.test.tsx:710` skipped-menu flow still passes — it selects the menuitem by `/group 1/i`, which the new label still satisfies).

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/ReviewNav.tsx frontend/src/components/__tests__/ReviewNav.test.tsx frontend/src/app/Review.tsx
git commit -m "feat(review): skipped-group nav shows video count, not faces"
```

---

## Final verification (after all tasks)

- [ ] Backend: `cd backend && . .venv/bin/activate && pytest tests/test_api_clusters.py -q` — all green.
- [ ] Frontend types: `cd frontend && pnpm exec tsc --noEmit` — no errors (the `SkippedItem.size → videos` change is type-checked across `Review.tsx`/`ReviewNav.tsx`).
- [ ] Frontend tests: `cd frontend && pnpm exec vitest run src/components/__tests__/CandidateTile.test.tsx src/components/__tests__/ReviewNav.test.tsx src/app/__tests__/Review.test.tsx` — all green.
- [ ] Lint: `cd frontend && pnpm exec biome check src/components/CandidateTile.tsx src/components/ReviewGroupGrid.tsx src/components/ReviewNav.tsx src/app/Review.tsx` — clean.
