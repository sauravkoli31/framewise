# Review: show video-count, not face-count (Design Spec)

**Date:** 2026-06-25 · **Status:** approved

## Goal

In the cluster review UI, the headline metric for a cluster/person should be **the number of distinct videos it's seen in**, not the face count. Users don't care that a cluster has "173 faces"; they care that the person appears "in 12 videos". The face-thumbnail grid (the mechanism for selecting/confirming which faces belong to a person) is unchanged — only the surfaced *count* changes from faces → videos.

## Scope

In scope: the review/cluster surfaces that today show a face count. Out of scope: the People page (already shows `video_count`), and any change to how review works (face grid + "Seen in" video strip stay).

## Backend

Add `video_count` = `COUNT(DISTINCT Face.video_id)` per cluster (batched across the queue, mirroring the existing per-cluster distinct-video computation in `framewise/faces/reference_candidates.py`) to the review endpoint in `framewise/api/routers/faces.py`:
- `ClusterReviewItem` (review-queue items) gains `video_count: int`.
- The skipped-clusters item (backing `ReviewNav`) gains `video_count: int`.

No change to People endpoints (they already return `video_count`).

## Frontend

- `frontend/src/lib/api/models.ts`: add `video_count: number` to `ClusterReviewItem` (and the skipped-item type).
- `frontend/src/components/ReviewNav.tsx`: `"Group {position} · {size} faces"` → `"Group {position} · {video_count} videos"`.
- `frontend/src/app/Review.tsx`: the cluster's headline face count → `"{video_count} videos"`. Drop the incidental "X faces" header on the faces grid (keep the thumbnails + selection). Keep the existing "Seen in" video strip.
- Wording: compact `"N videos"` (e.g. `"12 videos"`) in tight spots like the nav.

## Testing

- Backend: a test asserting the review queue returns the correct distinct `video_count` per cluster (a cluster whose faces span 3 videos → `video_count == 3`, independent of its face count).
- Frontend: a test asserting the review nav / cluster header renders "N videos" (and no longer the "N faces" headline).

## Out of scope (YAGNI)

People page (unchanged), the face grid's interaction, any new "review by video" flow.
