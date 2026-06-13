# Review name suggestions — design

**Date:** 2026-06-13
**Status:** Approved (design); pending implementation plan

## Problem

When a new video is ingested, faces that confidently match a confirmed person
(cosine ≥ `ASSIGN_COS = 0.45`) are auto-assigned by `assign_online` before
clustering, so they never reach review. But faces in the **uncertain band** —
too dissimilar to auto-assign, yet still plausibly someone the user has already
named — get grouped into a new provisional cluster and dropped into the review
queue with **no hint**, even when there is a near-match to an existing person.

The user reviews and names face groups; that labeling data should be used to
help tag new groups. This feature surfaces ranked "likely this person"
suggestions on unreviewed clusters so the user can confirm with one click.

## Goals / non-goals

**Goals**
- For each unreviewed cluster, surface up to `SUGGEST_TOP_K` ranked suggestions
  of which **confirmed** person it likely is.
- Accepting a suggestion is identical to manually naming the cluster: assign +
  lock the faces and propagate the person forward (via `assign_online`),
  fully undoable.
- Suggestions improve as the user names more people during a session.

**Non-goals**
- No change to clustering, `assign_online`, or `auto_merge_persons` behavior.
- No new persisted state / schema migration.
- No automatic (un-confirmed) assignment — every accept is an explicit user act.
- Quick-accept directly from the grid tile (deferred; see Decisions).

## Approach (chosen: A — compute-on-read)

The review endpoint computes suggestions on read by comparing each unreviewed
cluster's stored `centroid` against `person_representatives()` of confirmed
people. No schema change; reuses the cluster's already-stored centroid and the
existing rep machinery.

**Why compute-on-read over precompute/store:** the review queue already
invalidates and refetches after every name action
(`useInvalidateReview` in `frontend/src/hooks/queries/review.ts`), so each
person the user confirms mid-session immediately sharpens the suggestions on the
remaining queued clusters — the self-improving UX is free. Precomputing on the
recluster job would be stale until the next recluster and require a migration.

**Rejected alternatives**
- **B. Precompute & store on `FaceCluster`** — cheapest read but stale w.r.t.
  mid-session naming, kills the self-improving property, needs a migration +
  recompute hooks.
- **C. Lazy per-cluster endpoint** (like `/clusters/{cid}/hero`) — the grid
  shows the whole backlog, so it is either many requests or compute-on-expand
  only (no grid hint chips); reps recomputed per call unless cached.

## Backend

### Pure ranking — `faces/core.py` (purity-guarded seam)

```python
def rank_person_matches(centroid, rep_mat, owner, n_persons, top_k, floor):
    """centroid: unit (DIM). rep_mat: (sum_k, DIM) stacked person reps.
    owner: rep-row index -> person index in [0, n_persons). Returns up to
    top_k (person_index, score) pairs where score = max-over-that-person's-reps
    cosine and score >= floor, sorted by score desc."""
```

Pure NumPy. Mirrors the per-person-max logic in `assign_online`
(`faces/cluster.py:33-44`) but for a single centroid, returning a ranked list.

### Orchestration — new module `faces/suggest.py` (session-touching, like `medoids.py`)

```python
def cluster_suggestions(session, cluster_ids, *, top_k=cfg.SUGGEST_TOP_K,
                        floor=cfg.SUGGEST_COS) -> dict[int, list[dict]]:
    """{cluster_id: [{person_id, name, score, confidence}, ...]} ranked desc."""
```

- Build the rep matrix from `person_representatives()` **restricted to confirmed
  person ids** (`faces/identity.py: confirmed_person_ids_subq`) so provisional
  `Person N` rows are never suggested.
- Look up `Person.name` for the confirmed ids (for display).
- For each cluster id: unpack its stored `FaceCluster.centroid` and call
  `rank_person_matches`. If `centroid` is missing (legacy/pre-feature cluster),
  fall back to recomputing the centroid from the cluster's quality-passing faces;
  if there are none, return `[]` for that cluster.
- Reps + confirmed-name lookup are computed **once** per call, not per cluster.
- `confidence` label is derived from the score (see Config), included in the
  output so the UI does not duplicate the band thresholds.

**Edge cases**
- No confirmed people → empty rep matrix → every cluster gets `[]` (correct cold
  start: nothing to suggest yet).
- A cluster whose centroid matches a confirmed person ≥ `ASSIGN_COS` is allowed
  and surfaced as a **strong** suggestion (can happen when the person was
  confirmed *after* the cluster formed).

### Config — `faces/cluster_config.py`

```python
SUGGEST_COS = 0.32          # floor: surface a confirmed-person match >= this
SUGGEST_LIKELY_COS = 0.38   # >= this -> "likely", else "possible"
SUGGEST_TOP_K = 3           # max ranked suggestions per cluster
```

- Invariant: `SUGGEST_COS <= SUGGEST_LIKELY_COS <= ASSIGN_COS`.
- Confidence mapping: `score >= ASSIGN_COS (0.45)` → **strong**;
  `score >= SUGGEST_LIKELY_COS (0.38)` → **likely**; else → **possible**.
- These are defaults pending the per-library diagnostic (same posture as the
  existing `ASSIGN/CLUSTER/MERGE` defaults in this file); validate via
  `benchmarks/`.

## API contract — `api/routers/faces.py` `review_list`

Each review item gains a `suggestions` array. One batched `cluster_suggestions()`
call per page (reps computed once per request):

```json
{
  "cluster_id": 12, "version": 1, "size": 8, "status": "unreviewed",
  "hero_sha": "…", "videos": 2, "sample_crops": ["…"],
  "suggestions": [
    {"person_id": 3, "name": "Mom",  "score": 0.41, "confidence": "likely"},
    {"person_id": 7, "name": "Aunt", "score": 0.34, "confidence": "possible"}
  ]
}
```

- Cold start / no confirmed people → `"suggestions": []`.
- Add a person-count warn-log guard mirroring `MERGE_WARN_P` (the rep build is
  O(confirmed faces); guard protects very large libraries).
- `score` (raw cosine) is returned for sorting/debugging; the UI displays
  `confidence`, not a raw percentage (cosine 0.45 reading as "45%" would
  misleadingly look weak).

## Frontend

- **Model/client** (`frontend/src/lib/api/models.ts`, client): extend
  `ClusterReviewItem` with `suggestions: Suggestion[]`, where
  `Suggestion = { person_id: number; name: string; score: number; confidence:
  "strong" | "likely" | "possible" }`.
- **Expanded view** (`frontend/src/app/Review.tsx`): a ranked "Suggestions" chip
  row above the `NameCombobox`. Each chip shows `name · confidence`; clicking
  calls the **existing** `namePick({ person_id })` path, which routes to
  `name_cluster` with the currently-selected faces — identical to the "Same as
  last" quick action. No new mutation code; respects face deselection; undoable
  via the existing toast token. Empty suggestions → no row.
- **Grid tile** (`frontend/src/components/ReviewGroupGrid.tsx`): shows the
  **top-1** suggestion as a compact hint chip (e.g. `Likely Mom`) so the backlog
  is scannable without expanding. The chip is a hint only — tapping the tile
  opens the group as today; the user accepts in the expanded view (where strays
  can be deselected first). No suggestion → no chip.

## Data flow

```
detect -> embed
  -> assign_online (auto-assign faces with cosine >= 0.45 to confirmed people)
  -> recluster (provisional Person + FaceCluster with centroid for the rest)
  -> review_list: rank confirmed-person suggestions from cluster centroid
       vs reps, score >= SUGGEST_COS, top_k, with confidence labels
  -> UI: grid hint chip (top-1) + expanded ranked chip row
  -> accept -> name_cluster (assign + lock + propagate), undoable
  -> queue refetch -> remaining clusters' suggestions sharpen
```

## Testing

**Backend**
- `rank_person_matches` (pure): ordering by score; floor cutoff; `top_k` cap;
  ties; empty reps; single person.
- `cluster_suggestions`: confirmed-only filter (provisional persons excluded);
  correct names/scores; missing-centroid fallback; cold-start empty.
- `review_list` endpoint: suggestions present and well-formed; cold-start empty
  array; pagination unaffected.

**Frontend**
- Model parse includes `suggestions`.
- Expanded view: chip row renders ranked; clicking a chip calls `nameCluster`
  with the correct `person_id`, `version`, and `face_ids`; empty → no row.
- Grid tile: top-1 hint chip shows when present, absent when not; tapping the
  tile opens the group (unchanged).

**Benchmarks (stretch)**
- Add top-1 suggestion precision vs ground-truth labels to `benchmarks/` to tune
  `SUGGEST_COS` / `SUGGEST_LIKELY_COS`.

## Decisions

- **Accept semantics:** reuse `name_cluster` (assign + lock + propagate),
  identical to manual naming; fully undoable. *(chosen)*
- **Suggestion shape:** ranked top-N candidates (not just top-1). *(chosen)*
- **Grid accept:** hint-only chips for v1; one-tap quick-accept on the grid is a
  deferred follow-up. *(chosen)*
- **Compute strategy:** compute-on-read (Approach A). *(chosen)*

## Invariants / guardrails

- Never suggest a provisional (unconfirmed) person.
- No persisted state added; nothing in the clustering pipeline changes behavior.
- `faces/core.py` stays pure (NumPy only); all session access lives in
  `faces/suggest.py`.
- Config invariant `SUGGEST_COS <= SUGGEST_LIKELY_COS <= ASSIGN_COS` holds.
