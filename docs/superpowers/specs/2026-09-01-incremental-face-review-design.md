# Incremental Face Review Design

**Date:** 2026-09-01
**Status:** Approved for implementation planning

## Problem

Framewise currently withholds useful identity-review work until most or all of a
source's video pipeline has drained. The queue claims the lowest numeric priority
first, but the per-video stages are numbered in the opposite direction: all
`PROBE` jobs run before thumbnails, all thumbnails before sampling, and the
global `RECLUSTER` job runs after those higher-priority stages. Faces detected
before `RECLUSTER` also remain unassigned when there is no existing identity to
match, so `/clusters/review` has nothing to return. Finally, the People and Review
queries do not refresh when detection completes, leaving an already-open page on
its cached empty response.

The desired experience is to begin reviewing qualifying face groups immediately
after each video's face-detection transaction commits, while the rest of the
source continues processing.

## Goals

- Make qualifying unmatched face groups reviewable immediately per video.
- Let one video progress end-to-end instead of draining each stage across the
  whole source as a wave.
- Keep the People page limited to user-confirmed or user-named people.
- Show a live ready-to-review count and link on People.
- Refresh the Review landing grid as videos finish without disrupting a group
  that the user is actively reviewing.
- Retain global reclustering and conservative auto-merge as background
  maintenance.
- Preserve retry safety, confirmed-identity protections, and optimistic cluster
  version handling.

## Non-goals

- Showing provisional identities as ordinary People cards.
- Making source filesystem discovery commit incrementally. The source walk stays
  atomic so missing-file and tombstone safeguards are unchanged.
- Replacing global cross-video reclustering or auto-merge.
- Surfacing single, low-confidence, or quality-rejected detections for review.
- Adding a new worker role or queue type.

## Architecture

### Depth-first per-video scheduling

The queue orders ascending by `priority`, so downstream work must have lower
numbers than the upstream backlog it should preempt. Use the following relative
ordering:

| Stage | Priority |
|---|---:|
| `SCAN_SOURCE` | 5 (unchanged) |
| `DETECT_FACES` | 10 |
| `SAMPLE_FRAMES` | 20 |
| `THUMBNAIL` | 30 |
| `PROBE` | 40 |
| `RECLUSTER` | 50 (unchanged maintenance) |
| `HASH_VIDEO` | 200 (unchanged background work) |

After source discovery commits its queued probes, processing one probe creates a
higher-priority thumbnail, which creates a higher-priority sample job, which
creates a detection job. This produces the first completed video before the
remaining probe backlog drains. Dedicated detection workers continue to claim
only `DETECT_FACES`; an all-purpose worker follows the same ordering correctly.

### Immediate provisional clustering

`DETECT_FACES` already groups detections within a video and chooses a
representative crop for each group. Extend that transaction as follows:

1. Store the detected `Face` rows and retain the within-video label associated
   with each inserted face.
2. Run the existing `assign_online` path first. Faces sufficiently similar to an
   existing provisional or confirmed person attach to that person's best cluster.
3. Partition the remaining unassigned, non-ignored, quality-passing faces by
   their retained within-video label.
4. For each remaining group with at least
   `HDBSCAN_MIN_CLUSTER_SIZE` members (currently two):
   - compute the normalized centroid;
   - select the centroid-nearest medoid face;
   - create an internal provisional `Person`;
   - create a version-1 `UNREVIEWED` `FaceCluster` with that centroid and medoid;
   - assign the group faces to the new person and cluster;
   - use the medoid as the provisional person's cover face.
5. Leave smaller groups and quality-rejected faces unassigned as noise for a
   later global pass.
6. Mark the video `READY`, enqueue the existing coalesced `RECLUSTER` maintenance
   job, and commit once.

The Review API already selects `UNREVIEWED` clusters and uses live face/video
counts, so the new group becomes visible as soon as this transaction commits.
The People API continues filtering through `confirmed_person_ids_subq`; the new
provisional person therefore remains hidden until a review action locks/names it
or a ready reference confirms it.

### Background consolidation

The global `RECLUSTER` job keeps its current role and priority:

- group remaining unassigned noise that becomes meaningful across videos;
- conservatively auto-merge provisional duplicate people;
- compute missing heroes;
- retain the legacy `CLUSTERING` status safety sweep.

Because immediate groups are already assigned, `recluster` remains incremental
and does not recreate them. `assign_online` handles the common cross-video case
before maintenance runs. Auto-merge continues to bump moved cluster versions,
and confirmed/locked-person safeguards remain authoritative.

## Transaction and retry safety

- Face insertion, existing-person assignment, provisional group creation, video
  readiness, and maintenance enqueue all occur in one transaction. Any failure
  rolls the whole video operation back.
- A `DETECT_FACES` replay whose video is already `READY` is a no-op. This covers
  the crash window after the handler commit but before the job's terminal queue
  update, prevents duplicate provisional clusters, and protects any review that
  occurred after the original commit.
- A legitimate rescan remains valid because `SAMPLE_FRAMES` clears derived faces
  and sets the video back to `DETECTING` before enqueueing detection again.
- Failed or interrupted pre-commit detection leaves no committed faces or
  provisional groups and can be retried normally.
- Existing optimistic cluster-version checks continue to return HTTP 409 when a
  background merge genuinely supersedes the user's version. The established
  refresh path handles that conflict.

## Live UI behavior

### Shared processing signal

Mount a single identity-refresh hook in the application shell. It reuses the
existing gated progress stream: the adaptive jobs summary opens the SSE stream
only while queued or running work exists. The hook compares successive
`totals.detected` values and reacts only when that value increases or processing
settles.

On a newly detected video, refresh the lightweight identity read models:

- Review summary and navigation badge;
- People ready-to-review banner;
- confirmed People counts, because online assignment may add a new video;
- identity-attention suggestions.

Do not globally refetch the full infinite Review queues from the shell.

### People

People remains a confirmed-only surface. Add a ready-to-review banner above the
existing confirmed cards and also render it in the empty People state. It uses
the lightweight Review summary and displays:

- `N face group(s) ready to review`;
- `More may appear while videos are processing` while work is active;
- a link to `/review`.

The existing identity-attention section remains responsible for likely matches
to particular confirmed people and missing reference photos.

### Review

- When the landing grid is visible, a detected-count increase refetches its
  active queue(s), making new groups appear automatically.
- When a group is expanded, incoming work updates the summary/count but does not
  refetch or reorder the active infinite queue. The page records that new groups
  are pending and applies the refresh when the user returns to the landing grid
  or finishes the current review action.
- While the queue is empty and jobs are active, the empty state explains that
  videos are still processing and new groups will appear automatically.
- When processing is idle and the queue is empty, retain the ordinary completed
  empty state.
- SSE processing stops through the existing active-to-idle gate; the final
  one-shot refresh captures settled counts.

## Error handling

- A provisional-clustering exception follows the existing `_video_txn` path: the
  transaction rolls back, the video becomes `FAILED`, and the worker job records
  the error.
- Malformed progress SSE frames remain ignored by the existing stream parser.
- If the stream disconnects, the adaptive jobs-summary heartbeat and normal
  query focus behavior provide eventual refresh; no user action is lost.
- Review mutations continue using current error envelopes, undo logs, version
  checks, and conflict recovery.

## Testing strategy

Implementation follows red-green-refactor and adds coverage at three layers.

### Backend clustering tests

- Unmatched quality-passing within-video groups of size two or more immediately
  create an unreviewed provisional person/cluster.
- Faces matching an existing identity attach there and do not create a duplicate
  provisional group.
- Singletons and quality-rejected faces remain unassigned.
- A successful detection replay on an already-ready video is a no-op and creates
  no duplicate rows.
- Provisional people remain absent from `GET /people`; naming a group continues
  to make its person visible.

### Queue and API integration tests

- Priority ordering completes the first video's downstream chain while other
  videos still have queued probes.
- After the first detection commit, with other source work still queued,
  `GET /clusters/review` returns that video's group.
- `RECLUSTER` remains coalesced and background maintenance does not change
  confirmed identity semantics.

### Frontend tests

- The People banner shows the live backlog and processing copy.
- The processing-aware Review empty state changes back to the settled empty state
  when work becomes idle.
- A detected-count increase refreshes the landing grid.
- The same increase does not replace or reorder an expanded review; returning to
  the grid applies the deferred refresh.
- Identity refresh stops generating work after the active-to-idle transition.

## Acceptance criteria

- The first qualifying face group appears in Review within one progress-stream
  update after that video's detection transaction commits.
- Other videos may still be queued, sampling, or detecting when that group is
  reviewed.
- People shows only confirmed identities and a live ready-to-review banner.
- Active review context is stable while new groups arrive.
- No duplicate provisional groups are created by a post-commit job replay.
- Backend tests, frontend tests, frontend lint, frontend production build, and
  OpenAPI drift verification pass.
