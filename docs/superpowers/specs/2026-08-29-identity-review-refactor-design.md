# Framewise Identity Review Refactor — Design Spec

**Date:** 2026-08-29
**Status:** Approved direction, pending written-spec review

## 1. Goal

Refactor Framewise's People and Review experience into one coherent identity workflow that is fast for confident decisions and trustworthy for ambiguous ones.

The design has four outcomes:

1. A **Fast Confirm Lane** for high-confidence identity suggestions.
2. A **Focused Evidence View** for ambiguous groups, with faces, source videos, and the proposed person in one decision surface.
3. A **People Hub** that makes identity maintenance and useful next steps visible without a detached global photo-management rail.
4. **Persistent in-session recovery feedback** so selections survive failures and successful actions remain visible and undoable beyond a short-lived toast.

Success means a user can move from People → likely matches → confirmation → undo without losing context, while the existing local-first identity model and mutation contracts remain intact.

## 2. Inspiration and product fit

The direction was developed from the user's Karakeep library and the current Framewise implementation.

Relevant Karakeep references:

- **Beautiful UI** — explicit human-in-the-loop approval, status, and recovery surfaces.
- **Watermelon UI** — compact dashboard composition without turning every value into a card.
- **The Component Gallery** — consistent, reusable primitives instead of one-off controls.
- **60fps / Motion Primitives** — restrained feedback motion tied to state changes.
- **NumberFlow** — legible, accessible transitions for changing review counts.

Framewise already has a cohesive studio-minimal visual language. This is therefore an information-architecture and workflow refactor, not a palette or typography redesign.

## 3. Experience principles

### 3.1 Progressive evidence

Do not force every identity decision through the most detailed screen. Show high-confidence suggestions in the Fast Confirm Lane; expose the full evidence view with one action whenever the user is uncertain.

### 3.2 Confidence in words, evidence in context

Use human labels such as **Very likely**, **Likely**, and **Maybe**, paired with supporting context such as reference-photo agreement, prior videos, face count, and conflicting evidence. A confidence label never replaces evidence.

### 3.3 Preserve work until success

The UI must not clear face selections, the proposed person, or the current group until the server confirms the mutation. Network errors keep the decision intact and offer retry. A stale cluster response refreshes evidence before another write.

### 3.4 Reversible identity changes

Successful actions enter a session-scoped Recent Actions surface. Undo is not limited to a six-second toast. The server remains authoritative about whether an older action is still safe to undo.

### 3.5 Uncertainty belongs near the identity

People should show useful identity-maintenance work—likely groups and missing reference photos—near the affected person. Reference replacement and deletion live on Person Detail, not in a global right rail.

## 4. Review experience

### 4.1 Fast Confirm Lane

The Review landing defaults to high-confidence suggestions when any exist. Each candidate shows:

- the group hero crop;
- live face and distinct-video counts;
- the proposed person and reference avatar;
- a verbal confidence label;
- short evidence, such as “reference photo + 6 prior videos”;
- **Confirm _Name_** as the primary action; and
- **Evidence** as the secondary action.

Confirming a card disables only that card while pending. On success it transitions to a confirmed state, advances the reviewed count, enters Recent Actions, and then leaves the lane. The transition is short, state-driven, and removed under `prefers-reduced-motion`.

No “confirm all” action is included initially. Even a strong model suggestion is an identity-changing decision; one-click-per-group retains deliberate confirmation while still removing the current expanded-screen overhead.

### 4.2 Focused Evidence View

Opening **Evidence** presents:

- the complete, paginated face set with all faces selected by default;
- click/keyboard selection for excluding incorrect faces;
- the distinct source videos, with timestamps or moments for context;
- the best suggested identity and its reference image;
- short evidence reasons;
- a single primary confirmation action;
- search/create-another-person as the alternate identity path; and
- Skip and Not a Person as low-emphasis actions.

The current keyboard loop remains and is made visible in control labels where useful: arrows for previous/next, `S` for Skip, `X` for Not a Person, and the existing combobox keyboard behavior for identity selection.

The existing whole-backlog queue, load-all-faces behavior, video context, person-filtered bulk assignment, and version checks are retained. The refactor changes their hierarchy and component boundaries rather than removing capability.

### 4.3 Review navigation

Review remains one top-level route. “Fast Lane” and “Evidence View” are modes inside it, not new routes or top-level navigation items. A group can be opened directly in Evidence View and can return to the lane without losing the lane's scroll position.

## 5. People experience

### 5.1 People Hub

People becomes the identity overview rather than a grid plus a permanent photo-management rail.

The page contains:

1. **Needs Attention** — a compact section containing people with strong/likely unreviewed groups and confirmed people with no usable reference photo.
2. **Everyone** — the virtualized people grid, with video count and a small non-color-only identity state label.

The page retains **Add person from photos** as a page-level action. It opens the existing upload → embed → search → create-person flow in a modal or narrow-screen drawer instead of keeping `PhotosPanel` permanently visible. Closing and reopening the surface preserves an active reference search through the existing query state.

Likely-group actions open Review filtered to that person. Missing-reference actions open Person Detail at its reference section.

The approved visual included a “Possible duplicates” example to illustrate future extensibility. Duplicate-person detection and person merging are not part of this initial refactor because Framewise has no existing trustworthy duplicate signal or person-merge contract. The first release must not ship a dead Compare control.

### 5.2 Person Detail

Person Detail becomes the single identity workspace. It contains:

- the person's name, cover, confirmed-face count, and video count;
- an explicit reference state;
- likely groups awaiting confirmation;
- videos containing the person; and
- the person's reference images and reference actions.

The global `PhotosPanel` rail is removed. Creating a person from photos remains available from People Hub; managing an existing person's references is scoped to Person Detail. Reference upload, replacement, attachment, and deletion remain backed by the current endpoints and validation rules.

“Review likely matches” opens the person-filtered Review queue. Returning from Review restores the Person Detail context through normal browser navigation.

## 6. Trust, error handling, and undo

### 6.1 Mutation coordinator

A shared identity mutation coordinator wraps Review and reference mutations. It owns the common lifecycle:

1. Capture mutation variables and the local selection snapshot.
2. Disable the affected action while pending.
3. On success, append a Recent Action and invalidate the identity/review query families.
4. On a `cluster_superseded` conflict, retain the local decision, refresh the group's evidence, intersect the selected face IDs with faces that still exist, and ask the user to confirm again.
5. On a network/server failure, retain the entire decision and expose Retry and Save for Later.

“Save for Later” is client-side deferral for the current session; it does not introduce a server task model.

### 6.2 Recent Actions

Recent Actions is session-scoped and retains up to 10 successful identity actions in memory for the lifetime of the browser tab. Each entry contains:

- human-readable action text;
- affected face/group count;
- timestamp;
- undo token; and
- state: undoable, undoing, undone, or unavailable.

Undo calls the existing `/api/actions/undo` contract. If the server rejects an older token as unknown, already undone, or unsafe after a dependent change, the entry becomes unavailable and explains why. This design does not imply that every historical action can always be reversed.

Toasts may still announce success, but Recent Actions is the durable in-session recovery surface.

### 6.3 Empty and loading states

- No confident matches: Review opens the normal largest-group queue and explains that there are no quick confirmations available.
- No review work: show All Caught Up with a link back to People.
- No people: retain the first-run explanation and add direct source/setup action.
- Identity-attention endpoint unavailable: People still renders the existing people grid; the attention section shows a scoped retry state rather than failing the page.
- Reference still embedding: keep the current progress behavior and disable match review until ready.

## 7. Architecture

### 7.1 Chosen approach: thin identity facade

The implementation adds one aggregate read endpoint and preserves existing mutation contracts. This avoids N+1 queries on People while stopping short of a new persistent review-task subsystem.

No database migration is required.

### 7.2 New aggregate endpoint

Add:

```text
GET /api/identity/attention
```

Response envelope data:

```json
{
  "summary": {
    "review_total": 24,
    "confident_total": 8,
    "people_missing_references": 3
  },
  "likely_people": [
    {
      "person_id": 12,
      "name": "Maya K.",
      "cover_crop_sha": "…",
      "group_count": 3,
      "top_confidence": "strong"
    }
  ],
  "missing_references": [
    {
      "person_id": 18,
      "name": "Sam K.",
      "cover_crop_sha": "…",
      "video_count": 11
    }
  ]
}
```

Rules:

- `likely_people` includes only the top suggestion for each unreviewed cluster when confidence is `strong` or `likely`, grouped by person.
- Sort `likely_people` by strong-group count, then total group count, then person ID.
- `missing_references` includes confirmed people with no usable attached reference, ordered by video count descending then person ID.
- Counts and rows are computed in bounded grouped queries; the endpoint must not query once per person.
- Suggestion imports remain deferred so the API still boots in the ML-free Docker/egress configuration.
- The endpoint is read-only and uses the standard `ok(...)` envelope.

The existing review queue remains the source of individual group cards and evidence. The aggregate endpoint does not duplicate full group payloads.

### 7.3 Frontend boundaries

New or extracted units:

- `IdentityAttentionSection` — renders actionable People Hub attention rows.
- `CreatePersonFromPhotos` — reuses the current photo upload/search flow in an on-demand modal or drawer.
- `FastMatchLane` — renders confident queue items and card-level confirmation.
- `EvidenceReview` — owns the expanded evidence composition.
- `IdentityDecisionPanel` — suggestion, alternate person, and final action.
- `RecentActionsProvider` / `RecentActionsTray` — session action history and undo state.
- `useIdentityAttention` — aggregate read query.
- `useIdentityMutation` — shared mutation lifecycle and invalidation coordinator.

Existing focused components such as `FaceGrid`, `NameCombobox`, `ReviewNav`, `VideoCard`, reference hooks, and query-key families are reused.

`Review.tsx` becomes a route-level coordinator instead of retaining selection, navigation, mutation, evidence, shortcuts, landing layout, and detailed layout in one file. `People.tsx` becomes a page composition over attention and grid components. `PersonDetail.tsx` owns reference management for one person.

### 7.4 Query invalidation

Successful identity mutations invalidate:

- identity attention;
- review queue and review summary;
- affected cluster faces and videos;
- people list and affected person detail; and
- video queries when person membership changes.

The coordinator centralizes this bundle so People, Fast Lane, Evidence View, and reference flows do not drift into different refresh behavior.

## 8. Accessibility and responsive behavior

- Fast Confirm cards and evidence faces are keyboard reachable with visible focus.
- Confidence is conveyed by text and evidence, never color alone.
- Pending, success, conflict, offline, and undo results use appropriate live-region announcements.
- Focus moves predictably after confirmation: to the next Fast Lane card or the next Evidence View decision control.
- The People attention section becomes a single-column list on narrow screens.
- Evidence View stacks the decision panel below faces on narrow screens.
- Controls meet a 44px touch target where practical; terse keyboard labels remain supplementary.
- Motion is state-driven and removed with `prefers-reduced-motion`.

## 9. Verification strategy

### 9.1 Slice 1 — shared identity state

Implement the mutation coordinator and Recent Actions foundation.

Tests cover:

- selection retained on network failure;
- retry reuses the same mutation variables;
- stale-version refresh intersects selected IDs correctly;
- successful actions enter history;
- undo lifecycle and unavailable-token handling; and
- query invalidation bundle.

### 9.2 Slice 2 — identity attention and People

Add the aggregate endpoint, People Hub, and Person Detail composition.

Backend tests cover:

- strong/likely inclusion and possible-confidence exclusion;
- grouping and deterministic ordering;
- confirmed people missing references;
- empty results;
- bounded query behavior; and
- ML-free API boot.

Frontend tests cover attention routing, missing-reference routing, fallbacks, and preservation of the existing virtualized people grid.

### 9.3 Slice 3 — Review hierarchy

Extract Fast Match Lane and Focused Evidence View from the current route.

Tests cover:

- confident item selection;
- card-scoped pending state;
- Evidence transition and Back restoration;
- face inclusion/exclusion;
- keyboard navigation and shortcuts;
- conflict/offline recovery;
- focus advancement; and
- reduced-motion behavior.

### 9.4 Browser-level path

The primary end-to-end path is:

```text
People attention → person-filtered Review → open evidence → exclude a face
→ confirm identity → return to Person Detail → undo from Recent Actions
```

Run this at desktop and narrow widths. Existing golden-path, backend, frontend, E2E, Docker smoke, and egress gates remain green.

## 10. Implementation sequence

1. Shared types, query keys, mutation coordinator, and Recent Actions.
2. Identity attention endpoint and backend tests.
3. People Hub and Person Detail reference-management relocation.
4. Fast Confirm Lane extraction.
5. Focused Evidence View extraction and Review route simplification.
6. Cross-route focus, recovery, responsive, and E2E verification.

Each slice must be independently testable and leave existing routes usable.

## 11. Non-goals

- No ML model, clustering, threshold, or embedding changes.
- No database migration or persistent review-task table.
- No multi-user assignment, moderation, or audit subsystem.
- No duplicate-person detection or person-merge workflow in this phase.
- No visual redesign outside People and Review, apart from shared recovery UI required by these flows.
- No bulk “confirm all” action.
- No replacement of React, TanStack Query, Tailwind, shadcn/ui, or the existing API envelope.

## 12. Risks and mitigations

- **Suggestion aggregation cost:** compute once per endpoint request, group in memory after bounded database reads, and preserve deferred ML imports.
- **Review extraction regressions:** move behavior behind characterization tests before changing hierarchy.
- **Undo expectations:** label history as recent session actions and surface server rejection clearly; do not promise permanent reversibility.
- **Stale selections after conflicts:** intersect by face ID after refresh and require confirmation again.
- **Scope creep from the People Hub:** ship only likely groups and missing references; defer duplicate-person workflows.
- **Mobile evidence density:** stack the decision panel and preserve face-grid sizing rather than shrinking labels or controls.
