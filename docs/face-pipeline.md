# Framewise Face Pipeline

How Framewise turns raw video frames into named people: within-video face
handling, cross-video person unification, and reference-photo search. Produced
from a multi-persona code review (2026-07-06; every claim verified against the
code) — see the findings register at the end for what the review found and what
was fixed.

All identity math is cosine similarity on L2-normalized 512-d ArcFace
embeddings, so **cosine == dot product** everywhere. Pure, database-free
algorithms live in `backend/framewise/faces/core.py` (guarded by a purity test);
DB orchestration wraps them in `cluster.py`, `merge.py`, `suggest.py`,
`medoids.py`, `identity.py`. Thresholds are centralized in
`faces/cluster_config.py` (plus `ref_det_threshold` in `framewise/config.py`).

---

## 1. Single video: same face vs different faces

Within one video the pipeline must collapse the *same* person's many per-frame
detections (drifting with blur, angle, lighting) into one identity while keeping
*different* co-appearing people apart.

### Flow

1. **Detect + align + embed** — `faces/pipeline.py: process_frames` →
   `detect_and_align` → `faces/model.py: FaceModel` (InsightFace `buffalo_l`:
   RetinaFace detection at `det_size=(640,640)`, ArcFace recognition batched via
   `embed_batch`). The InsightFace default `det_thresh` (0.5) is the true floor
   for a detection to exist. Runs locally or on a remote GPU
   (`mlservice/app.py`) — same `process_frames` contract.
2. **Quality-flag** — `faces/quality.py`: `LOW_DET` (det_score < 0.65), `SMALL`
   (< 50 px), `BLURRY` (Laplacian var < 60), `BAD_POSE` (yaw > 35°). Flags, not
   filters: every detection becomes a `Face` row, but only `quality_flags == 0`
   ("passing") faces ever anchor identity (reps, assign, recluster).
3. **Within-video crop dedup** — `cluster.py: select_video_face_reps`, called
   from `handlers.py: detect_faces`: groups all detections with
   `greedy_threshold_labels` at `CLUSTER_COS=0.45` (`min_cluster_size=1`) and
   stores ONE JPEG crop per group (best det_score among passing members). This
   is **not** identity determination — every detection keeps its own `Face` row
   (own embedding/score/flags), sharing the group's `crop_sha`.
4. **Online assign** — `cluster.py: assign_online` (`ASSIGN_COS=0.45`): each
   unassigned passing face is matched (max over each person's ≤ `REP_K=3`
   KMeans-medoid representatives) against every existing person; ≥ 0.45 sets
   `person_id` and joins the face to that person's best-matching cluster (by
   stored centroid) so per-video tiles and video counts include it. Never
   creates a person; reference embeddings are excluded (poisoning guard).
5. **Two-stage recluster** — `handlers.py: recluster_job` (serialized by a
   Postgres advisory lock) → `cluster.py: recluster` → `core.py:
   two_stage_labels`, over still-unassigned, passing, non-ignored faces only:
   - **Stage 1 (intra-video, `INTRA_CLUSTER_COS=0.35`)**: greedy grouping within
     each video; each group ("unit") collapses to an L2-normalized mean
     centroid, cancelling per-frame drift.
   - **Stage 2 (cross-video, `CLUSTER_COS=0.45`)**: greedy grouping over unit
     centroids library-wide. Final clusters with fewer than
     `HDBSCAN_MIN_CLUSTER_SIZE=2` total faces become noise (left unassigned).
   `enforce_cannot_link` then splits user-ejected CANNOT pairs. Each surviving
   cluster mints a provisional `Person "Person N"` + `FaceCluster
   (status="unreviewed")`. Despite the constant names, **no HDBSCAN runs
   anywhere** — `HDBSCAN_MIN_SAMPLES` is vestigial.

`greedy_threshold_labels` tests each row against a group's **running aggregate
centroid**, never a single member, so it cannot single-linkage-chain two
identities.

### Why co-appearing people don't merge, and one person doesn't fragment

- **Over-merge (two people in one video)**: 0.35 sits far above the
  different-people cosine band (≈ < 0.13 at p95 on the tagged library);
  `benchmarks/gen_threshold_report.py` Case 2 shows 0 mixed groups on a real
  co-appearance clip.
- **Fragmentation (one person → many)**: the two-stage design is the fix —
  `benchmarks/eval_tagged_clustering.py`: precision 1.000, recall 0.969, ~1.9
  clusters/person vs 8.17 single-stage. Residual cross-video splits are folded
  by auto-merge (below) and human review.

---

## 2. Whole library: unifying the same face across videos

Four cooperating stages: online assign (above), batch recluster (above),
auto-merge, human review with suggestions.

### Auto-merge (`merge.py: auto_merge_persons`, `MERGE_COS=0.50`)

Complete-linkage clique merge over persons: a set of provisional persons merges
only if **every** pairwise max-rep cosine ≥ 0.50, the union has ≤ 1
**confirmed** person (named cluster or locked face), and no cross pair is
CANNOT-linked. The person×person similarity matrix is built with one matmul per
person against the stacked rep matrix + a per-person segment max (vectorized;
formerly an O(P²) pure-Python pair loop). Merges are soft (no lock, status
unchanged) and reversible via `review.undo()` (`kind="auto_merge"`). Survivor =
the confirmed person, else lowest id.

### Review suggestions (`suggest.py: cluster_suggestions`)

Ranks CONFIRMED persons against each unreviewed cluster's centroid via
`core.rank_person_matches` (max over person reps, incl. reference embeddings —
the one deliberate `include_references=True` path since it is human-reviewed).
Up to `SUGGEST_TOP_K=3` scoring ≥ `SUGGEST_COS=0.32`, labeled `strong`
(≥ ASSIGN_COS 0.45) / `likely` (≥ 0.38) / `possible`.

### Human-tag protection (verified)

Locked/named persons count as confirmed → a merge group admits at most one;
CANNOT-links block recluster grouping and auto-merge pairs; `assign_online` and
`auto_merge` never see reference embeddings.

### How results surface

- `GET /clusters/review`: unreviewed clusters ordered by **live distinct-video
  count** (the number each tile displays), size as tiebreak. Tiles show
  `videos` + a 3-tier suggestion hint (Very likely / Likely / Maybe).
- `GET /people`: confirmed people ordered by distinct-video count (the number
  the card shows), face count as tiebreak.
- Confirming (`name_cluster` / `merge_clusters` / `bulk_assign` / reference
  confirm) locks faces, marks clusters `named`, and makes the person eligible
  to seed suggestions/assignment/auto-merge. Everything is versioned
  (409 on stale) and undoable.

---

## 3. Reference photos: group/name by an uploaded image

Upload photos of a person → preview which videos likely contain them → confirm
which unreviewed clusters are them. Defining invariant (**poisoning guard**,
verified honored): a reference embedding feeds *suggestions and ranking only* —
it never auto-assigns, never auto-merges, never mutates clustering. The single
mutation path is the explicit, version-checked, undo-logged confirm.

### Flow

1. **Upload** — `POST /people/references`: 15 MiB byte cap, JPEG/PNG magic-byte
   sniff, stale-ref reaper, `PersonReference(status="pending")` row +
   `EMBED_REFERENCE` job.
2. **Embed** — `reference_handler.embed_reference`: decompression-bomb guards
   (50 MP / 8192 px), `pick_best_face` (prefers clean quality, then largest
   bbox), hard gate `det_score < ref_det_threshold (0.80)` →
   `failed/low_confidence`; else L2-normalized embedding stored, row `ready`.
3. **Search** — `POST /people/searches` (≤ 20 refs, deduped) →
   `MATCH_REFERENCE` job.
4. **Match** — `reference_search_handler.match_reference`:
   - **Videos**: scans EVERY passing, non-ignored face in 2000-row chunks;
     per-video score = max over faces × max over reference photos (double max —
     one strong face/photo pairing labels the video). Progress committed per
     chunk.
   - **Clusters**: `reference_candidates.load_candidates` (unreviewed clusters
     only; medoid faces must be quality-passing, embedded, and **not ignored**;
     live face/video counts) → `reference_match.rank_clusters_for_references`
     (max over medoids × refs), tiers via `tier_for_score`: strong ≥ 0.45,
     likely ≥ 0.38, possible ≥ 0.32, else dropped.
5. **Confirm** — `ReviewMatchesModal` tiles (labeled with live distinct-video
   counts) → `POST /people` (create) or `/people/{id}/attach-references`; both
   funnel through `review._confirm_clusters` (assign + lock + `named` + version
   bump + one undo token). Create rejects references already attached to a
   person (`reference_already_attached`) — same guard as the attach endpoints —
   and undo restores each reference's *prior* owner.

### Known design bounds

- Every cluster is scored by a **single frozen medoid** (`medoid_face_ids` is
  written once at creation); confirmed persons get up to 3 KMeans-medoid reps
  but unreviewed clusters get one. Bounded impact: the primary video search
  scans all faces directly; only the cluster-suggestion panel uses medoids.
  A REP_K-style multi-medoid refresh is future work.
- Multi-photo aggregation is **max**, not mean — intended recall behavior for
  varied angles/ages; miscalibration cannot commit anything (human confirm).
- References with non-zero `quality_flags` fold into the query at full weight
  (no down-weighting or UI badge yet); the 0.80 det gate is the load-bearing
  filter.

---

## 4. Settings calibration reference

| Constant | Value | Controls | Evidence status |
|---|---|---|---|
| (InsightFace `det_thresh`) | 0.5 | floor for a detection to exist | library default, untuned |
| `DET_MIN` / `MIN_BBOX_PX` / `BLUR_MIN` / `YAW_MAX_DEG` | 0.65 / 50 / 60 / 35 | quality flags (never delete) | heuristic |
| `INTRA_CLUSTER_COS` | 0.35 | stage-1 within-video consolidation | **evidence-backed**: precision 1.000 / recall 0.969 / ~1.9 clusters/person (`benchmarks/eval_tagged_clustering.py`); 0.35 chosen over 0.30 for margin above the different-people band |
| `CLUSTER_COS` | 0.45 | stage-2 cross-video grouping; crop dedup | **default**; indirect separation evidence only (Case 3 diff-people p95 < 0.45) |
| `ASSIGN_COS` | 0.45 | online auto-assign; "strong" tier | **default** pending diagnostic |
| `MERGE_COS` | 0.50 | complete-linkage auto-merge bar | **default**; config mandates setting from `diagnostics.analyze()` `operating_points.suggested_merge_cos` (FAR=1%) — never recorded |
| `SUGGEST_COS` / `SUGGEST_LIKELY_COS` / `SUGGEST_TOP_K` | 0.32 / 0.38 / 3 | suggestion floor / tier / count | **default**, no validation |
| `REP_K` / `REP_MIN_SUPPORT` | 3 / 2 | KMeans-medoid reps per person | heuristic |
| `HDBSCAN_MIN_CLUSTER_SIZE` | 2 | min surviving cluster size (misnamed — no HDBSCAN runs) | live |
| `HDBSCAN_MIN_SAMPLES` | None | nothing (vestigial) | dead |
| `MERGE_WARN_P` | 5000 | warn-log before large merge scan | heuristic |
| `REF_STRONG` / `REF_LIKELY` / `REF_FLOOR` | 0.45 / 0.38 / 0.32 | reference-match tiers | **default**; duplicate ASSIGN/SUGGEST values, named separately for future independent calibration; no reference-specific benchmark exists |
| `ref_det_threshold` | 0.80 | hard reject for reference photos | heuristic; deliberately stricter than DET_MIN (a single reference drives library-wide matching) |

Tested invariants (`tests/test_cluster_config.py`): `MERGE_COS >= CLUSTER_COS`,
`INTRA_CLUSTER_COS <= CLUSTER_COS`, `SUGGEST_COS <= SUGGEST_LIKELY_COS <=
ASSIGN_COS`.

### Calibration procedure (the recorded gap)

`CLUSTER_COS` / `ASSIGN_COS` / `MERGE_COS` / `SUGGEST_*` / `REF_*` ship as
reasoned defaults; the mandated per-library diagnostic has never been recorded.
To calibrate:

1. Run `python -m framewise.faces.diagnostics` (read-only; needs the live DB
   env). It prints genuine/impostor distributions and `operating_points`
   (`far_1pct`, `far_0_1pct`, `eer`, `suggested_merge_cos`).
2. Set `MERGE_COS := suggested_merge_cos` (note the survivorship-bias caveat:
   genuine pairs are measured on already-merged persons).
3. Pick `CLUSTER_COS`/`ASSIGN_COS` above impostor p95/FAR-1% while keeping
   genuine recall high; keep `SUGGEST_*` in the impostor tail below ASSIGN.
4. Re-validate `INTRA_CLUSTER_COS` with `benchmarks/eval_tagged_clustering.py`
   (sweep 0.30–0.45) and `gen_threshold_report.py`.
5. `REF_*` needs a reference-photo-vs-cluster benchmark (does not exist yet).
6. Record every chosen value's evidence in `cluster_config.py` comments.

---

## Appendix: 2026-07-06 multi-agent review findings register

10 sonnet/opus reviewers (3 subsystems × ML-calibration / correctness /
product-reporting personas + a settings auditor) produced 46 findings; deduped
to 20; each survivor adversarially verified by two opus agents (refutation +
materiality lenses): **10 confirmed, 5 plausible, 5 refuted**.

Confirmed → fixed on this branch:

| # | Finding | Fix |
|---|---|---|
| 1 | `create_person_from_reference` could silently steal an attached reference; undo permanently detached it from its true owner | cross-person guard (`reference_already_attached`) + undo restores prior `person_id` (`review.py`) |
| 2 | Reference cluster candidates scored faces the user explicitly untagged (`load_candidates` missing `Face.ignored` filter) | filter added; live face/video counts replace frozen `FaceCluster.size` (`reference_candidates.py`) |
| 3 | Faces auto-assigned to a provisional person were invisible in the video People strip and undercounted cluster video totals (`cluster_id` never set) | `assign_online` joins the face to the person's best-matching cluster (`cluster.py`) |
| 4 | Reference-match modal showed stale face count with the wrong noun | tiles show live `video_count` + "videos" (`ReviewMatchesModal.tsx`) |
| 5 | "Largest" review sort ordered by stale raw size while tiles display video count | server orders by live distinct-video count (`faces.py`); match-sort tiebreaks on `videos` (`reviewSort.ts`) |
| 6 | People grid ordered by raw face count while cards display video count | ordered by distinct-video count (`people.py`) |
| 7 | Video group modal repeated one pixel-identical crop dozens of times | display-level dedup by `crop_sha`; counts/tag action unchanged (`VideoPeopleStrip.tsx`) |
| 8 | `auto_merge_persons` rebuilt the person-pair matrix with an O(P²) Python loop under the global advisory lock | vectorized segment-max build (`merge.py`); moving off the lock left as future work |
| 9 | `greedy_threshold_labels` is order-dependent (deterministic, not order-invariant) | accepted design tradeoff — dominant effect is precision-preserving over-splitting, reconciled by auto-merge + review; documented above |
| 10 | Frozen single-medoid cluster representation never refreshes | bounded (suggestion panel only); documented as future work |

Plausible → addressed or documented:

- `align_face` crashed the whole video's DETECT_FACES job on degenerate
  (all-coincident) landmarks → None-guard fallback crop added (`align.py`).
- `INTRA_CLUSTER_COS <= CLUSTER_COS` invariant untested → test added.
- Compact review badge collapsed strong+likely into one label → "Very likely"
  added (3 tiers on all surfaces).
- Reference thresholds uncalibrated / quality-flagged refs unweighted →
  documented in §4 (needs a reference benchmark, not a code change).

Refuted (verified non-issues): assign-vs-recluster race splitting a known
person; "suggested_merge_cos computed but never consumed" framed as a defect
(it's the documented calibration procedure, §4); multi-photo max needing a
min-support gate; suggestion tiers needing to consult the library diagnostic;
INTRA=0.35 "not reproducible / 0.30 strictly better" (0.35 was chosen for
co-appearance margin; both operate at precision 1.000).
