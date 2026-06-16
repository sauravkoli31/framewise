# Distinct-Face Crops (store one crop per distinct face per video) — Design

**Date:** 2026-06-16
**Status:** Approved (brainstorming) → ready for implementation plan
**Owner:** Framewise

## Problem

`detect_faces` saves a face crop JPEG (and a Face row) for **every detection in every sampled frame**. A video with 3 people across hundreds of keyframes produces hundreds–thousands of near-duplicate crop images of the same few faces. We care about the **distinct faces** in a video, not every detection — so we should generate and store one crop per distinct face, not 1000s.

The library currently holds 59,778 faces across 272 videos (~220/video), each with its own crop JPEG — overwhelmingly repeats of a few people.

## Goals

1. Store **one crop image per distinct face per video** (not per detection).
2. **Never generate** the throwaway per-detection crops (not generate-then-delete).
3. **Keep every detection's embedding** (and Face row) — global people-clustering accuracy is unchanged.
4. No new job; done in one pass inside `detect_faces`.

## Non-goals (out of scope)

- Pruning the sampled **detection-frame** JPEGs (they're needed during detection and as the review-hero background). Face crops only.
- Changing the global clustering model (`assign_online` / `recluster`, incl. the recent concurrency fix).
- Reducing Face rows or embeddings (we explicitly keep all embeddings).
- Data migration — the owner rebuilds the library fresh.

## Design (Approach A — within-video grouping at detect time)

Rewrite the body of `detect_faces` (`backend/framewise/faces/handlers.py`):

1. **Detect + embed all frames (unchanged inference):** keep the existing chunked `backend.process_frames(images)` loop, but instead of `imencode`+save+insert per detection, **collect** every detection in memory as a record: `(frame_id, det_index, bbox, det_score, flags, embedding, aligned)` where `aligned` is the 112×112 BGR crop array from `FaceResult`.
2. **Within-video grouping:** stack all collected embeddings into an `(N, 512)` matrix and run the existing pure grouping `greedy_threshold_labels(mat, threshold=cfg.CLUSTER_COS, min_cluster_size=1)`. `min_cluster_size=1` so every detection — including a person seen once — gets a group label. Each group = one distinct face in the video.
3. **One crop per group:** for each group, pick the **representative** = the detection with the highest `det_score` among those with `quality_flags == 0` (fall back to highest `det_score` overall if the group has none passing). `cv2.imencode(".jpg", rep.aligned)` → `save_image_bytes(..., ArtifactKind.CROP, ...)` → `rep_crop_sha`. Save **only** these representative crops.
4. **Store all Face rows:** insert one `Face` per detection (all embeddings preserved), with `crop_sha = its group's rep_crop_sha` (shared within the group), and its own `bbox`, `det_score`, `frame_id`, `det_index`, `quality_flags`, `embedding`.
5. **Tail unchanged:** `assign_online(s, v.id)` → set `CLUSTERING` → `enqueue_coalesced(RECLUSTER)`.

So a video's stored **crop count = its distinct-face (within-video group) count**, while Face rows / embeddings remain one-per-detection.

### Component boundaries

- The grouping + representative selection is a **pure function** `select_video_face_reps(embeddings, det_scores, quality_flags) -> (group_labels, rep_index_per_group)` in `backend/framewise/faces/cluster.py` (alongside the other clustering helpers) — unit-testable without a DB or images. `detect_faces` calls it, then does the I/O (save the rep crops, insert the rows).

### Memory

`detect_faces` holds all of a video's detections (embedding ~2 KB + aligned crop ~37 KB each) in memory before grouping. Bounded by frames × faces-per-frame: a typical video is a few thousand detections (~tens of MB); even a crowded worst case stays well within the worker's budget. Acceptable.

### Why clustering is unaffected

`recluster` / `assign_online` operate on `Face.embedding` (via `load_face_matrix`), which we keep for every detection — so global clustering sees exactly the same data as today. Crop sharing only changes which image a Face points to (a real, representative face of that within-video group), so the review UI and `compute_cluster_heroes` still resolve valid face images.

## Caveat (acknowledged)

"Distinct faces" = the greedy within-video groups at `CLUSTER_COS=0.45`, which **over-segment** one person into a few groups (angle/lighting). So a 3-person video yields ~10–20 crops, not exactly 3 — still a ~90%+ cut, and it never merges two different people into one crop (safe direction). Tightening to fewer crops is a later threshold tweak, out of scope here.

## Testing

- **Pure grouping + representative selection** (unit): synthetic embeddings (two tight identity clusters + a singleton) → assert correct group labels (`min_cluster_size=1`, no noise) and that the chosen representative is the highest-`det_score` quality-passing member; quality-flag fallback when a group has none passing.
- **detect_faces e2e** (existing fixtures): a clip whose frames yield repeated detections of the same face → assert (a) distinct `crop_sha` count == number of within-video groups (≪ number of Face rows), (b) every Face row has a non-null `crop_sha` that is one of the representative shas, (c) all Face rows still carry embeddings, (d) the video reaches READY after clustering.
- **Regression:** `test_faces_handlers`, `test_pipeline_integration`, `test_faces_recluster_handler`, hero tests stay green (clustering + hero still resolve).

## Risks & mitigations

- **Memory hold for very crowded videos** → bounded by detection count; if ever a concern, cap collected detections per video (YAGNI now).
- **A within-video group spanning two near-identical people** → the safe direction (over-segmentation) makes this unlikely at 0.45; and embeddings are all kept, so global clustering still separates them — only the shared *crop image* could be slightly off, never the identity data.
- **Representative is a low-quality crop** (group has no quality-passing member) → acceptable; it's the best available face of a real detection.
