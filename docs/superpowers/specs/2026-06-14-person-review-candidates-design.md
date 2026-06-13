# Review more groups like this person — design

**Date:** 2026-06-14
**Status:** Approved (design); pending implementation plan

## Problem

Clicking a person in the People section opens the Library filtered to that
person (`/library?people=<id>`). But the library only shows videos already
attributed to them — it gives no hint that there may be **unreviewed face
groups that are likely the same person**, sitting in the review queue. The user
has to discover and name those groups manually by scrolling the full review
backlog.

We want to surface, from the person's library view, that "there are N more face
groups that look like this person" and send the user straight to a review queue
scoped to just those candidates, so confirming them is a focused, one-click-each
task.

## Goals / non-goals

**Goals**
- In Library, when a single person is selected, show a banner when there are
  unreviewed clusters that are likely that person, with a CTA into a filtered
  review queue.
- A filtered review page that shows **only** the candidate clusters for one
  person, reusing the existing review UI and actions.
- Reuse the existing `cluster_suggestions` logic — no new clustering or scoring.

**Non-goals**
- No global re-sort of the main review queue (an earlier, separate idea — dropped).
- No multi-person banner (only when exactly one person is selected).
- No new persisted state / schema migration.
- No change to clustering, suggestion scoring, or the naming/eject/undo flow.

## Candidate definition

An unreviewed cluster is a **candidate for person X** when X is its **#1
ranked suggestion** at **strong or likely** confidence (cosine ≥
`SUGGEST_LIKELY_COS`; excludes the weaker "possible" tier). This reuses
`framewise.faces.suggest.cluster_suggestions` unchanged.

## Approach (chosen: extend the existing review endpoint)

### Backend — `GET /clusters/review?suggested_person=<id>`

Add an optional `suggested_person: int | None` query param to the existing
[`review_list`](../../../backend/framewise/api/routers/faces.py) handler.

- **Unset (default):** behaves exactly as today — unreviewed clusters ordered by
  `size` desc, paginated. No change to current callers.
- **Set:** compute `cluster_suggestions` for **all** unreviewed clusters, keep
  only those whose top suggestion is `person_id == suggested_person` with
  `confidence in {"strong", "likely"}`, order the survivors by **suggestion
  score descending** (most confident first), then paginate with the existing
  cursor scheme. Each item is built the same way as today (size, videos,
  hero_sha, sample_crops, suggestions).
- `total` reflects the **filtered** candidate count, so the same response powers
  the banner count and the review page.

Notes:
- This computes suggestions across all unreviewed clusters per request (not
  per-page). Cheap at current scale (~142 clusters); can be cached later if it
  grows. Out of scope now.
- The `cluster_suggestions` import stays deferred (inside the handler) so the API
  keeps booting ml-free (phase0 docker-smoke/egress invariant).
- Invalid/zero/unknown `suggested_person` yields an empty queue (`total: 0`),
  not an error.

### Frontend — shared query

`useReviewQueue` gains an optional `person` argument. With it set, the query key
becomes `["clusters", "review", { person }]` and it requests
`?suggested_person=<id>`. The Library banner and the filtered Review page use the
**same** hook/key, so the suggestion computation is fetched once and cached
(react-query dedupes). Returns `{ items, total, ... }` as today.

### Frontend — Library banner

A new `PersonReviewBanner` component, modeled on the existing
[`ReviewBanner`](../../../frontend/src/app/People.tsx) in People.tsx.

- Rendered in [Library.tsx](../../../frontend/src/app/Library.tsx) **only when
  exactly one person is selected** (`filters.people.length === 1` and no
  `clusters` selected) **and** the candidate `total > 0`. Hidden otherwise
  (including while loading / on error).
- Copy: *"N more face group{s} look like {name}."*
- CTA: **"Review them →"** linking to `/review?person=<id>`.

### Frontend — filtered Review page

[Review.tsx](../../../frontend/src/app/Review.tsx) reads `?person=<id>` from the
URL and passes it to `useReviewQueue`.

- A header chip shows the active filter — *"Likely: {name} ✕"*. The ✕ clears the
  `person` param (back to the full queue).
- All existing actions (name / not-a-person / eject / undo) and the cursor/prev-
  next navigation work unchanged. Naming a candidate as that person is the
  intended outcome.
- The person's display name comes from the existing people query (`usePeople`),
  looked up by id.

## Data flow

```
People → click person → /library?people=<id>
  Library → useReviewQueue(person=id) ──┐
     (banner if total>0)                │ shared cached query
  CTA → /review?person=<id>             │  GET /clusters/review?suggested_person=<id>
  Review → useReviewQueue(person=id) ───┘     → filter top-match strong/likely
                                               → order by score desc → paginate
```

## Testing

**Backend (pytest + TestClient):**
- `?suggested_person=X` returns only clusters whose top suggestion is X at
  strong/likely; excludes "possible" and non-top matches.
- Results ordered by suggestion score desc; `total` equals the filtered count.
- Unset param returns the current unfiltered behavior (regression).
- Unknown/zero person id → empty queue, `total: 0`, HTTP 200.

**Frontend (vitest):**
- Banner renders only for a single selected person with `total > 0`; hidden for
  0 candidates, 2+ people, or while loading; CTA href is `/review?person=<id>`.
- Review page reads `?person=<id>`, requests the filtered queue, renders the
  filter chip, and clearing the chip drops the param.

## Out of scope

- Global review-queue re-sort.
- Multi-person banners / multi-person filtered review.
- Caching/precomputation of suggestions.
