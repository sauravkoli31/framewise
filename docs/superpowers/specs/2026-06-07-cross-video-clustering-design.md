# Framewise — Cross-Video Face Clustering Fix (Design Spec)

**Status:** Approved design (pending final user review) · **Date:** 2026-06-07

> Symptom: the **same person appearing in multiple videos is not clustered into one Person**. Investigation shows the cause is the clustering *policy and thresholds*, not the embedding model. This spec fixes the clustering so cross-video identities unify, without reintroducing false merges and while keeping the user in control.

---

## 1. Problem & Root Cause

Clustering is already **global across all videos** (`recluster()` pulls all unassigned faces library-wide; `assign_online()` matches a new video's faces against global person medoids). So the architecture *intends* cross-video unification. The same person still splits across videos because of four compounding causes found in the code:

1. **Under-merge by design.** `ASSIGN_COS = CLUSTER_COS = 0.50` ([cluster_config.py](../../../backend/framewise/faces/cluster_config.py)) is strict for ArcFace; genuine cross-video pairs (different lighting/camera/angle/age) routinely fall in cosine 0.3–0.5 and are rejected. Comments confirm the deliberate "favor splitting over false merges" tradeoff.
2. **Sparse appearances dropped.** `HDBSCAN_MIN_CLUSTER_SIZE = 3`: a person seen in only 1–2 quality frames forms a group < 3 → dropped to noise (unassigned), guaranteeing a cross-video miss.
3. **Splits are permanent.** `recluster()` only touches **unassigned** faces; assigned faces are authoritative and never reconsidered, and **there is no person↔person merge step**. Once two videos produce two `Person` rows for the same identity, nothing rejoins them.
4. **Single-mean medoid.** Cross-video unification hinges on one comparison: a new face vs. the person's *mean* embedding (`person_medoids`). A single mean cannot represent multi-modal appearance (glasses on/off, indoor/outdoor), so it fails exactly when appearance varies across videos.

The embedding model (`buffalo_l` RetinaFace + ArcFace) produces identical vectors regardless of source video; it is **not** the bottleneck. Model swap (AdaFace) is explicitly **deferred** (see §8).

---

## 2. Goals & Non-Goals

### Goals
- The same person across multiple videos clusters into **one** Person under realistic appearance variation.
- People who appear in only 1–2 quality frames are no longer silently dropped to noise.
- **No increase in false merges.** Favor a missed merge over mixing two identities; every automatic merge is reversible.
- Decisions are driven by **measured data** from the user's library, not guessed constants.
- Preserve the existing churn-free/incremental design and **user control** (named/confirmed people are never auto-altered).

### Non-Goals (deferred)
- Model swap to AdaFace + re-embed migration (revisit only if the diagnostic shows genuinely weak embeddings, cosine < ~0.3 on real same-person pairs).
- GPU inference.
- Per-library online self-tuning of thresholds from user merge/split history (future refinement).
- Any change to detection, alignment, or the quality gate.
- Frontend/UI changes beyond what existing endpoints already surface.

---

## 3. Locked Decisions

| Decision | Choice |
|---|---|
| Core mechanism | **A1**: k diverse representatives per person + conservative **soft, reversible** auto-merge pass |
| Sequencing | **Diagnostic first** (Phase 0, read-only) → parameters chosen from measured data → fixes |
| Fix scope | min_cluster_size, multi-medoid matching, auto-merge pass, threshold tuning (all four) |
| Model | **Keep `buffalo_l`** — model swap deferred |
| Merge semantics | Soft (no `locked`, status stays provisional), reversible via existing `undo` plumbing |
| Safety | Never merge two **user-confirmed** persons; respect **CANNOT-link** constraints; skip `ignored` faces |
| Representatives | Up to `k` (default 3) diverse unit vectors per person via farthest-point sampling over quality faces |
| Matching rule | **max cosine over representative pairs** (assign + merge) |
| Singletons | `min_cluster_size = 2` (not 1) — rely on merge pass + review to consolidate stragglers |
| Reversibility | Auto-merge logged via `_log`; existing kind-agnostic `undo()` reverses it |

---

## 4. Architecture & Components

All changes live in the existing `backend/framewise/faces/` module plus one read-only diagnostic script. No schema migration is required (reuses existing `Face`, `FaceCluster`, `Person`, `FaceConstraint`, `ActionLog`).

### 4.1 Phase 0 — Diagnostic (read-only)
**`scripts/diagnose_clustering.py`** — measures the real DB and prints, without writing anything:
- Genuine **cross-video same-person** cosine distribution (p5 / p50 / p95), computed within each existing Person across faces from different `video_id`s.
- **Impostor** cosine distribution: nearest *different*-person cosine (p50 / p95 / max).
- Count of persons appearing in only **one** video; count of faces currently dropped to **noise**; number of **singleton** / tiny clusters.
- A **suggested separation threshold** (a point separating the genuine vs. impostor distributions, e.g. genuine-p5 vs impostor-p95 crossover) to seed `MERGE_COS` / `ASSIGN_COS`.
- Runnable as `python -m scripts.diagnose_clustering` (and a `make diagnose-clustering` target). Guarded to perform **no writes**.

The diagnostic output is recorded in the implementation plan and used to set the constants in §4.5. If real data is unavailable, fall back to the documented defaults in §4.5 and note the assumption.

### 4.2 Representatives — `faces/medoids.py`
- Add `person_representatives(session, k=cfg.REP_K) -> dict[int, np.ndarray]` returning up to `k` **diverse** unit vectors per person, selected by **farthest-point sampling** over that person's quality-passing faces (deterministic seed = lowest face id). For persons with ≤ k quality faces, return all of them.
- Keep existing `person_medoids()` for backward compatibility / callers that want the single mean; `person_representatives` is the new path for matching and merging.

### 4.3 Online assignment — `faces/cluster.py::assign_online`
- Match each unassigned, quality-passing face against **max cosine over a person's representatives** (`person_representatives`), assign to the best person if max ≥ `ASSIGN_COS`.
- Behavior otherwise unchanged (still per-video scoped input, still leaves non-matches for batch recluster).

### 4.4 Auto-merge pass — new `faces/merge.py`
- `auto_merge_persons(session, *, merge_threshold=cfg.MERGE_COS, rep_k=cfg.REP_K) -> dict`:
  1. Build `person_representatives` for all persons.
  2. Form candidate pairs where **max rep-to-rep cosine ≥ merge_threshold**.
  3. **Guards (a pair is skipped if any apply):**
     - Both persons are **user-confirmed** (any member `locked=True`, or any of their clusters `status=='named'`). Provisional↔provisional merges proceed; provisional→confirmed merges *into* the confirmed person.
     - A **CANNOT-link** constraint exists between any face of person A and any face of person B.
  4. Merge connected components greedily, **most-similar pair first**; the **survivor** is the confirmed person if present, else the lowest person id (stable/deterministic).
  5. Reassign faces and point clusters at the survivor; recompute the survivor's centroid/medoid; delete emptied persons.
  6. **Soft semantics:** do **not** set `locked`; do **not** mark clusters `named` (a provisional survivor keeps `status='unreviewed'`). Reuse `review._snapshot_faces` / `_snapshot_clusters` / `_log` with `kind='auto_merge'` so the existing **`undo()`** reverses it unchanged.
- Returns `{"merged_pairs": n, "persons_removed": m}` for logging.
- Complexity O(P² · k²) over persons; acceptable for local libraries. Log a warning when P is large (e.g. > 5000).

### 4.5 Thresholds — `faces/cluster_config.py`
Add/adjust (final values set from §4.1 diagnostic; defaults below if no data):
- `REP_K = 3`
- `MERGE_COS = 0.55` (conservative; **strictly ≥ CLUSTER_COS**)
- `ASSIGN_COS = 0.45` (lowered from 0.50)
- `CLUSTER_COS = 0.45` (lowered from 0.50)
- `HDBSCAN_MIN_CLUSTER_SIZE = 2` (lowered from 3)

Invariant: `MERGE_COS ≥ CLUSTER_COS ≥ floor` — never set the merge bar below the grouping bar (would invite chained false merges).

### 4.6 Pipeline wiring — `faces/handlers.py::recluster_job`
- After `recluster(s)`, call `auto_merge_persons(s)` **before** flipping videos `CLUSTERING → READY`. Single serialized worker makes this safe (same assumption the current code already relies on).

---

## 5. Data Flow

```
detect_faces
  └─ per frame: detect → align → quality-gate → embed → Face row
  └─ assign_online            (multi-medoid: max cosine over reps ≥ ASSIGN_COS)
  └─ enqueue RECLUSTER
recluster_job
  └─ recluster()              (greedy centroid grouping, min_cluster_size=2)
  └─ auto_merge_persons()     (soft, reversible, guarded cross-person merge)
  └─ flip CLUSTERING → READY
```

User-facing review (`name`, `merge`, `eject`, `not_a_person`, `undo`) is unchanged and remains authoritative; auto-merge never overrides it.

---

## 6. Error Handling & Safety

- **False-merge containment:** conservative `MERGE_COS`; never merge two confirmed persons; CANNOT-link respected; `ignored` faces skipped; every auto-merge reversible via `undo`.
- **Determinism:** representative selection and merge ordering are deterministic (seeded by face/person id) so reclustering is reproducible and test-stable.
- **Idempotence:** re-running `recluster_job` after a no-op converges (no oscillation): once merged, the survivor's reps subsume the merged faces, so no new candidate pairs are produced.
- **Constraint integrity:** auto-merge reads `FaceConstraint` (CANNOT) the same way `recluster` does; eject's CANNOT-link continues to prevent re-merge.

---

## 7. Testing Strategy

New/extended `backend/tests/` (pytest), TDD per task:
- `test_faces_representatives.py` — farthest-point sampling returns ≤ k diverse reps; ≤k faces returns all; deterministic.
- `test_faces_assign_multimedoid.py` — a face matching a *non-mean* representative is assigned (would fail under single-mean).
- `test_faces_automerge.py` — merges two provisional persons of the same identity; **does not** merge two `named` persons; **respects** CANNOT-link; skips `ignored`; result is **undoable** via `undo`; idempotent on re-run.
- `test_faces_min_cluster_size.py` — a 2-face same-person group is retained (not noise) at `min_cluster_size=2`.
- Extend `test_faces_recluster_realdata.py` — synthesize two "videos" of one identity with appearance variation; assert a **single** Person after `recluster + auto_merge`.
- Regression: all existing face tests stay green, **especially** the false-merge guards (`test_faces_recluster_constraints.py`, `test_faces_review_*`).
- Diagnostic: a small test that `diagnose_clustering` runs on a seeded DB and writes nothing.
- Gate: `make phase0` green (backend + frontend + e2e + docker-smoke + egress).

---

## 8. Deferred: Model Swap (AdaFace)

If, and only if, §4.1 shows **genuine cross-video same-person cosine p50 < ~0.45 OR the genuine/impostor distributions overlap** (genuine-p5 < impostor-p95 under the production max-over-reps operator) — i.e. no threshold separates same-person from impostor on this library's footage — revisit swapping the recognition model to **AdaFace** (ONNX), which is purpose-built for low-quality faces. (The earlier "<0.3" trigger was too pessimistic: ~0.3 is roughly the ArcFace verification floor even on a good model.) That work would add an embedding-version stamp + full re-embed/re-cluster migration and is **out of scope here**. Note AdaFace is not threshold-compatible with ArcFace — a swap requires re-running this diagnostic and re-tuning.

---

## 9. Risks

| Risk | Mitigation |
|---|---|
| Auto-merge mixes two people (false merge) | Conservative `MERGE_COS`, never-merge-two-named, CANNOT-link respected, fully reversible, diagnostic-validated separation |
| `min_cluster_size=2` creates noisy pairs | Diagnostic quantifies impact first; merge pass + review consolidate; still ≥2 (not 1) |
| Threshold lowering raises false positives | `MERGE_COS ≥ CLUSTER_COS` invariant; values seeded from measured separation, not guessed |
| O(P²) merge cost on huge libraries | Acceptable for local scale; warn-log when P large; representatives cap comparisons |
| Behavior change surprises existing data | Auto-merge is reversible; no schema change; named/confirmed people untouched |

---

## 10. Persona Review Revisions (v2)

After four senior-persona reviews (Solution Architect, ML Engineer, Vision/Face-Recognition ML Engineer, Senior SWE), the following decisions **supersede** the v1 sections above where they conflict. The implementation plan ([../plans/2026-06-07-cross-video-clustering.md](../plans/2026-06-07-cross-video-clustering.md)) reflects v2.

**Blocking fixes (verified):**
1. **Diagnostic location** — lives in `backend/framewise/faces/diagnostics.py` (importable as `framewise.faces.diagnostics`), run via `python -m framewise.faces.diagnostics`. (A repo-root `scripts/` module is NOT importable from the `backend/`-cwd pytest context and would error the whole suite at collection.)
2. **Diagnostic methodology** — genuine and impostor cosines are both measured with the **same max-over-representatives operator** the merge pass uses (not face-pairs vs mean-to-mean, which over-states separation). Output reports the **EER threshold** and a **FAR-target threshold** (FAR≈0.1% and 1% on the impostor distribution) with the genuine recall implied at each; the conservative auto-merge uses the FAR-target value. Pairs are capped/aggregated per person to avoid prolific-identity skew, and genuine cosine is stratified by face size and blur. The report carries a survivorship-bias caveat (genuine measured on already-merged easy pairs).
3. **Auto-merge is complete-linkage (clique), not connected-components.** A set of persons merges only if **every** pairwise person similarity ≥ `MERGE_COS` (and no cross CANNOT-link, ≤1 confirmed person). This removes the single-linkage chaining that connected-components/union-find would reintroduce — the exact failure the greedy grouper already avoids.
4. **Task-8 integration test** uses the real `fixtures/faces/` embeddings via `process_frame`, splitting each identity across two "videos", asserting same-person → one Person AND the two identities are **never merged** (negative/false-merge check). Synthetic data uses realistic variance (perturbation scale ≈0.02–0.05, not 0.15+, which is near-orthogonal in 512-d).

**Design refinements:**
5. **Representatives via KMeans-medoid** (sklearn, already a dependency), not farthest-point sampling: per person, KMeans(`REP_K`) over quality faces; each mode's representative is the member nearest its mode mean; modes with < `REP_MIN_SUPPORT` members are dropped as likely noise (fallback: overall medoid). This gives appearance-mode coverage **without** selecting outlier crops (farthest-point seeks extrema, which become impostor bridges under max-over-reps).
6. **`MERGE_COS` seed = 0.50** (down from 0.55), final value from the corrected diagnostic's FAR-target. Clique-merge + clean reps make a lower threshold safe. Invariant unchanged: `MERGE_COS ≥ CLUSTER_COS`.
7. **`assign_online` vectorized** — one matmul over a stacked rep matrix with a rep→person index + per-person max, not a Python loop over persons.
8. **No survivor centroid/medoid recompute** in auto-merge (v1 §4.4.5 dropped): `assign_online` derives matching from `person_representatives` (recomputed from faces), so stored cluster centroids are off the hot path; recomputing them would require snapshotting for undo with no benefit.
9. **Undo id-reuse safety** — auto-merge snapshots each removed person's `created_at`; `undo()` recreates persons before restoring faces/clusters (FK order), and if an id has been reused by a *different* person since the merge it **raises `undo_unsafe`** rather than silently reattaching faces to the wrong person.
10. **Warn-log** when person count exceeds `MERGE_WARN_P` (default 5000) before the O(P²·k²) pair scan.

**Deferred (with rationale):**
- Promoting `_log`/`_snapshot_*` into a shared `snapshots.py` module — architectural nicety, not correctness; `merge.py` imports the helpers from `review.py` for now to keep the change focused.
- An indexed `ActionLog.token` column — schema migration, against the no-migration goal; instead `undo()` re-verifies exact token equality after the substring `LIKE` match.
- Formal clustering metrics (BCubed/V-measure) in the diagnostic — beyond MVP needs; the EER/FAR operating-point analysis is sufficient.

**Undo granularity (documented):** one auto-merge ActionLog row covers a whole merged group; undo restores the entire group to separate provisional persons (not pairwise).
