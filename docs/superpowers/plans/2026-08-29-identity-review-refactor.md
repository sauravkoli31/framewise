# Framewise Identity Review Refactor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a fast-confirm/evidence-review workflow and a People identity hub with reliable in-session undo and recovery.

**Architecture:** Add one read-only identity-attention endpoint over the existing identity tables and suggestion engine. Keep all existing write contracts, centralize frontend invalidation/recovery, and split the oversized Review and People routes into focused components.

**Tech Stack:** FastAPI, SQLAlchemy, pytest, React 19, TypeScript 6, TanStack Query 5, React Router 7, Tailwind CSS 4, Vitest, Testing Library, MSW, Playwright.

**Spec:** `docs/superpowers/specs/2026-08-29-identity-review-refactor-design.md`

## Global Constraints

- No ML model, clustering, threshold, or embedding changes.
- No database migration or persistent review-task table.
- No duplicate-person detection, person merge, or bulk “confirm all” action.
- Keep existing mutation endpoints and the standard `{ok,data}` envelope.
- Suggestions must remain deferred imports so the API boots without local ML dependencies.
- Preserve the existing create-person-from-photos workflow.
- All new controls must be keyboard reachable, use text in addition to color, and respect `prefers-reduced-motion`.
- Do not modify or stage unrelated untracked files `analysis-report.md` or `issues-draft.md`.

---

## File Structure

### Backend

- Create `backend/framewise/api/routers/identity.py` — aggregate identity-attention read endpoint.
- Create `backend/tests/test_identity_attention.py` — endpoint behavior, ordering, empty-state, and ML-free boot coverage.
- Modify `backend/framewise/api/app.py` — register the identity router.
- Modify `backend/framewise/api/routers/faces.py` — add the live `faces` count to review queue items.
- Modify `backend/framewise/api/routers/people.py` — add confirmed `face_count` to Person Detail.
- Modify `openapi.json` only through the existing OpenAPI export command after the endpoint is stable.

### Frontend data and state

- Modify `frontend/src/lib/api/models.ts` — identity-attention and recent-action types.
- Modify `frontend/src/lib/api/client.ts` — `fetchIdentityAttention`.
- Create `frontend/src/hooks/queries/identity.ts` — query key, query hook, and shared invalidation helper.
- Create `frontend/src/state/RecentActionsContext.tsx` — bounded in-session action history reducer/provider.
- Create `frontend/src/components/RecentActionsTray.tsx` — persistent undo/recovery surface.
- Modify `frontend/src/main.tsx` and `frontend/src/app/Shell.tsx` — provider and tray placement.

### Frontend People

- Create `frontend/src/components/people/IdentityAttentionSection.tsx` — likely-match and missing-reference actions.
- Create `frontend/src/components/people/CreatePersonFromPhotos.tsx` — on-demand wrapper around the existing photo flow.
- Modify `frontend/src/app/People.tsx` — identity hub composition and removal of the permanent photo rail.
- Modify `frontend/src/app/PersonDetail.tsx` — scoped reference management and likely-match entry point.

### Frontend Review

- Create `frontend/src/components/review/FastMatchLane.tsx` — confident suggestion cards and card-scoped confirmation.
- Create `frontend/src/components/review/EvidenceReview.tsx` — extracted face/video evidence layout.
- Create `frontend/src/components/review/IdentityDecisionPanel.tsx` — suggestion, combobox, and decision actions.
- Create `frontend/src/hooks/useIdentityMutation.ts` — preserved decision state, history append, and shared invalidation.
- Modify `frontend/src/app/Review.tsx` — route-level queue/mode/navigation coordinator.

### Tests

- Create `frontend/src/state/__tests__/RecentActionsContext.test.tsx`.
- Create `frontend/src/components/people/__tests__/IdentityAttentionSection.test.tsx`.
- Create `frontend/src/components/review/__tests__/FastMatchLane.test.tsx`.
- Create `frontend/src/hooks/__tests__/useIdentityMutation.test.tsx`.
- Modify page tests and `frontend/src/mocks/handlers.ts` for the new endpoint and compositions.
- Modify `frontend/e2e/golden_path.spec.ts` with the People → Review → Undo path.

---

### Task 1: Identity Attention API

**Files:**
- Create: `backend/framewise/api/routers/identity.py`
- Create: `backend/tests/test_identity_attention.py`
- Modify: `backend/framewise/api/app.py`
- Modify: `backend/framewise/api/routers/faces.py`
- Modify: `backend/tests/test_api_clusters.py`

**Interfaces:**
- Consumes: `FaceCluster`, `Face`, `Person`, `PersonReference`, `ClusterStatus`, `confirmed_person_ids_subq()`, and deferred `cluster_suggestions(session, cluster_ids)`.
- Produces: `GET /api/identity/attention` returning `summary`, `likely_people`, and `missing_references` in the standard envelope.

- [ ] **Step 1: Write endpoint tests for grouping and ordering**

Create fixtures with two confirmed people, ready/pending references, and three unreviewed clusters. Monkeypatch the deferred suggestion function so results are deterministic:

```python
def fake_suggestions(_session, cluster_ids):
    return {
        cluster_ids[0]: [{"person_id": mom.id, "name": "Mom", "score": .91, "confidence": "strong"}],
        cluster_ids[1]: [{"person_id": mom.id, "name": "Mom", "score": .82, "confidence": "likely"}],
        cluster_ids[2]: [{"person_id": dad.id, "name": "Dad", "score": .65, "confidence": "possible"}],
    }
```

Assert `review_total == 3`, `confident_total == 2`, Mom has `group_count == 2`, Dad is absent from `likely_people`, and only confirmed people without a ready attached reference appear in `missing_references`.

- [ ] **Step 2: Run the focused backend test and verify failure**

Run: `cd backend && uv run pytest tests/test_identity_attention.py -q`

Expected: FAIL because `/api/identity/attention` is not registered.

- [ ] **Step 3: Implement the aggregate endpoint**

Create a router with one endpoint. Query unreviewed clusters once, compute suggestions once, group only top `strong`/`likely` matches, and fetch person/video/reference metadata with grouped queries. Preserve deterministic ordering:

```python
@router.get("/identity/attention")
def identity_attention():
    with make_session_factory(get_engine())() as session:
        from framewise.faces.suggest import cluster_suggestions
        clusters = session.scalars(
            select(FaceCluster)
            .where(FaceCluster.status == ClusterStatus.UNREVIEWED.value)
            .order_by(FaceCluster.id)
        ).all()
        suggestions = cluster_suggestions(session, [c.id for c in clusters])
        return ok(_build_attention(session, clusters, suggestions))
```

`_build_attention` must return JSON-ready dictionaries and must not issue one query per person.

- [ ] **Step 4: Register the router and add empty-state coverage**

Add the router in `create_app()` after `people_router`. Add a test asserting empty arrays and zero counts for an empty database.

- [ ] **Step 5: Add a live face count to review queue items**

Extend the existing grouped review-page query with `count(Face.id)` and return `"faces": face_counts.get(c.id, 0)` beside the legacy frozen `size`. Update `test_api_clusters.py` to eject or reassign a face and assert `faces` reports current membership while `size` remains the historical cluster size.

- [ ] **Step 6: Verify backend behavior**

Run: `cd backend && uv run pytest tests/test_identity_attention.py tests/test_faces_suggest.py tests/test_openapi_drift.py -q`

Expected: identity tests PASS; OpenAPI drift may fail until Task 7 exports the final schema.

- [ ] **Step 7: Commit the API slice**

```bash
git add backend/framewise/api/app.py backend/framewise/api/routers/identity.py backend/framewise/api/routers/faces.py backend/tests/test_identity_attention.py backend/tests/test_api_clusters.py
git commit -m "feat(api): add identity attention summary"
```

---

### Task 2: Frontend Identity Query Contract

**Files:**
- Modify: `frontend/src/lib/api/models.ts`
- Modify: `frontend/src/lib/api/client.ts`
- Create: `frontend/src/hooks/queries/identity.ts`
- Create: `frontend/src/hooks/queries/__tests__/identity.test.tsx`
- Modify: `frontend/src/mocks/handlers.ts`

**Interfaces:**
- Consumes: `GET /identity/attention` from Task 1.
- Produces: `IdentityAttention`, `identityKeys.attention`, `useIdentityAttention()`, and `invalidateIdentityQueries(queryClient, affected?)`.

- [ ] **Step 1: Define the exact TypeScript response**

```ts
export interface IdentityAttention {
  summary: {
    review_total: number;
    confident_total: number;
    people_missing_references: number;
  };
  likely_people: Array<{
    person_id: number;
    name: string;
    cover_crop_sha: string | null;
    group_count: number;
    top_confidence: "strong" | "likely";
  }>;
  missing_references: Array<{
    person_id: number;
    name: string;
    cover_crop_sha: string | null;
    video_count: number;
  }>;
}
```

Add `faces: number` to `ClusterReviewItem`; retain `size` for backward-compatible raw cluster metadata.

- [ ] **Step 2: Write a failing query-hook test**

Use MSW to return one likely person and assert `result.current.data?.likely_people[0].name === "Mom"`.

- [ ] **Step 3: Run the hook test**

Run: `cd frontend && pnpm exec vitest run src/hooks/queries/__tests__/identity.test.tsx`

Expected: FAIL because the hook and client function do not exist.

- [ ] **Step 4: Add the client and hook**

```ts
export function fetchIdentityAttention() {
  return apiGet<IdentityAttention>("/identity/attention");
}

export const identityKeys = { attention: ["identity", "attention"] as const };

export function useIdentityAttention() {
  return useQuery({
    queryKey: identityKeys.attention,
    queryFn: fetchIdentityAttention,
  });
}
```

Add an MSW default response with Mom in `likely_people` and Dad in `missing_references`.

- [ ] **Step 5: Centralize invalidation**

Export a plain helper accepting `QueryClient` so review and reference hooks can share it:

```ts
export function invalidateIdentityQueries(qc: QueryClient, personId?: number) {
  void qc.invalidateQueries({ queryKey: identityKeys.attention });
  void qc.invalidateQueries({ queryKey: reviewKeys.queue });
  void qc.invalidateQueries({ queryKey: reviewKeys.summary });
  void qc.invalidateQueries({ queryKey: peopleKeys.list });
  if (personId != null)
    void qc.invalidateQueries({ queryKey: peopleKeys.detail(personId) });
}
```

Avoid a circular runtime import by keeping query-key factories in a dependency-safe module or using type-only imports where required.

- [ ] **Step 6: Verify and commit**

Run: `cd frontend && pnpm exec vitest run src/hooks/queries/__tests__/identity.test.tsx src/hooks/queries/__tests__/review.test.tsx src/hooks/queries/__tests__/references.test.tsx`

```bash
git add frontend/src/lib/api/models.ts frontend/src/lib/api/client.ts frontend/src/hooks/queries/identity.ts frontend/src/hooks/queries/__tests__/identity.test.tsx frontend/src/mocks/handlers.ts
git commit -m "feat(ui): add identity attention query"
```

---

### Task 3: Recent Actions and Shared Recovery State

**Files:**
- Create: `frontend/src/state/RecentActionsContext.tsx`
- Create: `frontend/src/state/__tests__/RecentActionsContext.test.tsx`
- Create: `frontend/src/components/RecentActionsTray.tsx`
- Create: `frontend/src/components/__tests__/RecentActionsTray.test.tsx`
- Modify: `frontend/src/main.tsx`
- Modify: `frontend/src/app/Shell.tsx`

**Interfaces:**
- Consumes: existing `undoAction(token)` and identity invalidation helper.
- Produces: `RecentAction`, `useRecentActions()`, `addAction()`, `undoActionById()`, and a shell-level tray.

- [ ] **Step 1: Write reducer/provider tests**

Test newest-first insertion, cap at 10 entries, undoing → undone, and undo rejection → unavailable. Use this shape:

```ts
export interface RecentAction {
  id: string;
  message: string;
  detail: string;
  undoToken: string;
  createdAt: number;
  state: "undoable" | "undoing" | "undone" | "unavailable";
  error?: string;
}
```

- [ ] **Step 2: Run tests and verify failure**

Run: `cd frontend && pnpm exec vitest run src/state/__tests__/RecentActionsContext.test.tsx`

Expected: FAIL because the provider does not exist.

- [ ] **Step 3: Implement the bounded provider**

Use a reducer with explicit `add`, `undoing`, `undone`, and `unavailable` actions. Generate IDs with `crypto.randomUUID()` when available and a timestamp/counter fallback in tests. Keep state in memory only.

- [ ] **Step 4: Build and test the tray**

Render the newest action in a persistent, non-modal bottom tray with an expandable history affordance only when more than one action exists. `Undo` invokes `undoActionById` and announces state changes with `aria-live="polite"`.

- [ ] **Step 5: Place provider and tray**

Wrap `RouterProvider` with `RecentActionsProvider` inside `QueryClientProvider`. Render `RecentActionsTray` once in `Shell` next to the existing toaster.

- [ ] **Step 6: Verify and commit**

Run: `cd frontend && pnpm exec vitest run src/state/__tests__/RecentActionsContext.test.tsx src/components/__tests__/RecentActionsTray.test.tsx src/app/__tests__/Shell.test.tsx`

```bash
git add frontend/src/state/RecentActionsContext.tsx frontend/src/state/__tests__/RecentActionsContext.test.tsx frontend/src/components/RecentActionsTray.tsx frontend/src/components/__tests__/RecentActionsTray.test.tsx frontend/src/main.tsx frontend/src/app/Shell.tsx
git commit -m "feat(ui): add persistent recent identity actions"
```

---

### Task 4: People Identity Hub

**Files:**
- Create: `frontend/src/components/people/IdentityAttentionSection.tsx`
- Create: `frontend/src/components/people/__tests__/IdentityAttentionSection.test.tsx`
- Create: `frontend/src/components/people/CreatePersonFromPhotos.tsx`
- Modify: `frontend/src/app/People.tsx`
- Modify: `frontend/src/app/PersonDetail.tsx`
- Modify: `frontend/src/app/__tests__/People.test.tsx`
- Modify: `frontend/src/app/__tests__/PersonDetail.test.tsx`
- Modify: `backend/framewise/api/routers/people.py`
- Modify: `backend/tests/api/test_people_detail_and_cover.py`

**Interfaces:**
- Consumes: `useIdentityAttention`, existing people/person hooks, `PhotosPanel`, `ReviewMatchesModal`, and routes `/review?person=:id` and `/people/:id`.
- Produces: Needs Attention rows, on-demand create-person photo flow, and person-scoped reference management.

- [ ] **Step 1: Write attention-section component tests**

Assert:

```ts
expect(screen.getByRole("link", { name: /review 3 likely groups for mom/i }))
  .toHaveAttribute("href", "/review?person=1");
expect(screen.getByRole("link", { name: /add reference photo for dad/i }))
  .toHaveAttribute("href", "/people/2#references");
```

Also test loading, empty, and scoped-error retry states.

- [ ] **Step 2: Run tests and verify failure**

Run: `cd frontend && pnpm exec vitest run src/components/people/__tests__/IdentityAttentionSection.test.tsx`

- [ ] **Step 3: Implement `IdentityAttentionSection`**

Render at most the endpoint-provided rows; do not issue per-person queries. Use verbal state labels and preserve semantic links.

- [ ] **Step 4: Convert the permanent photo rail to on-demand UI**

Create `CreatePersonFromPhotos` around the existing `MatchReviewProvider`, `PhotosPanel`, and `ReviewMatchesModal`. People gets an **Add person from photos** button that opens a dialog on desktop and the same stacked content on narrow layouts. Do not reset active reference IDs merely by closing the surface.

- [ ] **Step 5: Recompose People**

Remove the always-visible `PhotosPanel` rail. Keep the virtualized grid, rename behavior, clustering quality, match progress, image-size control, and empty state. Insert Needs Attention above Everyone.

- [ ] **Step 6: Recompose Person Detail**

Keep reference management attached to the person, add the identity/reference state label, and add `/review?person={id}` entry when likely groups exist. Keep existing videos and match candidates.

Add confirmed `face_count` to `GET /api/people/{id}` using the same non-ignored, locked-face semantics as the people list. Extend `test_people_detail_and_cover.py` to assert the field for a person with confirmed faces and for a reference-only person.

- [ ] **Step 7: Verify and commit**

Run: `cd frontend && pnpm exec vitest run src/components/people/__tests__/IdentityAttentionSection.test.tsx src/app/__tests__/People.test.tsx src/app/__tests__/PersonDetail.test.tsx`

```bash
git add backend/framewise/api/routers/people.py backend/tests/api/test_people_detail_and_cover.py frontend/src/components/people/IdentityAttentionSection.tsx frontend/src/components/people/__tests__/IdentityAttentionSection.test.tsx frontend/src/components/people/CreatePersonFromPhotos.tsx frontend/src/app/People.tsx frontend/src/app/PersonDetail.tsx frontend/src/app/__tests__/People.test.tsx frontend/src/app/__tests__/PersonDetail.test.tsx
git commit -m "feat(ui): turn People into an identity hub"
```

---

### Task 5: Shared Identity Mutation Lifecycle

**Files:**
- Create: `frontend/src/hooks/useIdentityMutation.ts`
- Create: `frontend/src/hooks/__tests__/useIdentityMutation.test.tsx`
- Modify: `frontend/src/hooks/queries/review.ts`
- Modify: `frontend/src/hooks/queries/people.ts`

**Interfaces:**
- Consumes: mutation functions that return `{undo_token}`, `invalidateIdentityQueries`, and `useRecentActions`.
- Produces: a reusable mutation wrapper that appends history on success and exposes preserved variables on error.

- [ ] **Step 1: Write lifecycle tests**

Cover success, offline retry, and `cluster_superseded`:

```ts
const mutation = useIdentityMutation({
  mutationFn: async (vars: Vars) => result,
  describe: (_result, vars) => ({ message: "Mom confirmed", detail: `${vars.faceIds.length} faces` }),
  affectedPersonId: (_result) => 1,
});
```

Assert success adds history and invalidates; failure leaves `lastVariables` available; retry calls the function with the exact same object.

- [ ] **Step 2: Run tests and verify failure**

Run: `cd frontend && pnpm exec vitest run src/hooks/__tests__/useIdentityMutation.test.tsx`

- [ ] **Step 3: Implement the generic hook**

Use TanStack `useMutation`. Do not optimistically remove queue items. Expose `retryLast()` and `lastVariables`; let the route own face-ID intersection after a conflict refresh.

- [ ] **Step 4: Route existing review/reference mutations through shared invalidation**

Replace duplicated query invalidation bundles without changing their public hook signatures. Reference creation/attachment and cluster naming/bulk assignment/not-a-person must append suitable recent actions when invoked from the new surfaces.

- [ ] **Step 5: Verify and commit**

Run: `cd frontend && pnpm exec vitest run src/hooks/__tests__/useIdentityMutation.test.tsx src/hooks/queries/__tests__/review.test.tsx src/hooks/queries/__tests__/references.test.tsx`

```bash
git add frontend/src/hooks/useIdentityMutation.ts frontend/src/hooks/__tests__/useIdentityMutation.test.tsx frontend/src/hooks/queries/review.ts frontend/src/hooks/queries/people.ts
git commit -m "refactor(ui): centralize identity mutation recovery"
```

---

### Task 6: Fast Lane and Focused Evidence Review

**Files:**
- Create: `frontend/src/components/review/FastMatchLane.tsx`
- Create: `frontend/src/components/review/__tests__/FastMatchLane.test.tsx`
- Create: `frontend/src/components/review/EvidenceReview.tsx`
- Create: `frontend/src/components/review/IdentityDecisionPanel.tsx`
- Modify: `frontend/src/app/Review.tsx`
- Modify: `frontend/src/app/__tests__/Review.test.tsx`

**Interfaces:**
- Consumes: `ClusterReviewItem`, review query hooks, existing `FaceGrid`, `NameCombobox`, `ReviewNav`, `ReviewToolbar`, `VideoCard`, and shared mutation/history state.
- Produces: Fast Lane for top `strong`/`likely` suggestions and Evidence View for any group.

- [ ] **Step 1: Write Fast Lane tests**

Given strong, likely, possible, and unsuggested groups, assert only strong/likely groups render in Fast Lane. Confirm posts the suggested `person_id`, disables only the acted-on card, and opens Evidence when requested.

- [ ] **Step 2: Run the test and verify failure**

Run: `cd frontend && pnpm exec vitest run src/components/review/__tests__/FastMatchLane.test.tsx`

- [ ] **Step 3: Implement `FastMatchLane`**

Use the top suggestion only. Render `Very likely` for `strong` and `Likely` for `likely`. Keep one confirmation per group and include live face/video evidence already present on the queue item.

- [ ] **Step 4: Characterize and extract Evidence View**

Before moving markup, keep or add route tests for: all faces selected, deselection, video context, pagination, combobox behavior, previous/next, Skip, Not a Person, same-as-last, and Back restoration. Extract without changing these behaviors.

- [ ] **Step 5: Make `Review.tsx` a coordinator**

Derive:

```ts
const confident = items.filter((item) => {
  const confidence = item.suggestions?.[0]?.confidence;
  return confidence === "strong" || confidence === "likely";
});
```

Default to Fast Lane when `personId == null && confident.length > 0`; keep person-filtered bulk selection as the filtered landing; otherwise keep the normal largest-group grid. Evidence opens by cluster ID and Back restores the prior landing mode and scroll position.

- [ ] **Step 6: Add conflict/offline surfaces**

For `cluster_superseded`, refetch evidence, intersect selected IDs, and require a second confirmation. For other errors, render Retry and Save for Later without clearing the decision.

- [ ] **Step 7: Verify and commit**

Run: `cd frontend && pnpm exec vitest run src/components/review/__tests__/FastMatchLane.test.tsx src/app/__tests__/Review.test.tsx`

```bash
git add frontend/src/components/review/FastMatchLane.tsx frontend/src/components/review/__tests__/FastMatchLane.test.tsx frontend/src/components/review/EvidenceReview.tsx frontend/src/components/review/IdentityDecisionPanel.tsx frontend/src/app/Review.tsx frontend/src/app/__tests__/Review.test.tsx
git commit -m "feat(ui): add fast and evidence review lanes"
```

---

### Task 7: Accessibility, Contract, and End-to-End Verification

**Files:**
- Modify: `frontend/e2e/golden_path.spec.ts`
- Modify: `frontend/src/app/__tests__/smoke.test.tsx`
- Modify: `openapi.json`
- Modify only as required by failing checks: touched files from Tasks 1–6.

**Interfaces:**
- Consumes: completed identity workflow.
- Produces: verified keyboard/mobile/recovery flow and synchronized OpenAPI contract.

- [ ] **Step 1: Add the primary browser path**

Exercise:

```text
People Needs Attention → Review person matches → Evidence → exclude one face
→ confirm → Recent Actions → Undo → restored review item
```

Assert visible focus after confirmation and run the flow at the existing desktop viewport plus a narrow mobile project or explicit `page.setViewportSize({width: 390, height: 844})`.

- [ ] **Step 2: Verify reduced motion and live regions**

Emulate reduced motion and assert the workflow still advances without relying on animation. Component tests must find polite live regions for pending, conflict, offline, success, and undo results.

- [ ] **Step 3: Export OpenAPI and verify drift**

Run the repository's existing export target from the Makefile or:

```bash
cd backend && uv run python scripts/export_openapi.py ../openapi.json
```

Then run: `cd backend && uv run pytest tests/test_openapi_drift.py -q`

- [ ] **Step 4: Run focused quality gates**

```bash
cd frontend && pnpm exec vitest run src/state/__tests__/RecentActionsContext.test.tsx src/components/people/__tests__/IdentityAttentionSection.test.tsx src/components/review/__tests__/FastMatchLane.test.tsx src/hooks/__tests__/useIdentityMutation.test.tsx src/app/__tests__/People.test.tsx src/app/__tests__/PersonDetail.test.tsx src/app/__tests__/Review.test.tsx
cd frontend && pnpm run lint
cd frontend && pnpm run build
cd backend && uv run pytest tests/test_identity_attention.py tests/test_faces_suggest.py tests/test_openapi_drift.py -q
```

- [ ] **Step 5: Run the full repository gate**

Run: `make phase0`

Expected: backend, frontend, E2E, Docker smoke, and egress checks all pass. If Docker is unavailable, record the exact unavailable gate and run every remaining local gate.

- [ ] **Step 6: Review the diff and commit verification changes**

Confirm no unrelated user files are staged and no placeholder/dead duplicate UI remains.

```bash
git add openapi.json frontend/e2e/golden_path.spec.ts frontend/src/app/__tests__/smoke.test.tsx
git commit -m "test: verify identity review workflow"
```
