# Shippable clustering defaults. ASSIGN/CLUSTER/MERGE are DEFAULTS pending the
# Task-1 diagnostic on the real library; set MERGE_COS from operating_points
# .suggested_merge_cos (FAR=1%) before merge. Invariant: MERGE_COS >= CLUSTER_COS.
ASSIGN_COS = 0.45           # online: assign a face to a person if max-over-reps cosine >= this
CLUSTER_COS = 0.45          # batch grouping (cross-video): a per-video identity centroid joins a group iff cosine >= this
# Two-stage recluster intra-video threshold: faces within ONE video are first
# consolidated at this (lenient) threshold and averaged into one centroid per
# identity, then those centroids are clustered cross-video at CLUSTER_COS. 0.35
# sits well above the different-people cosine band (~<0.13 at p95 on the tagged
# library) so co-appearing distinct people never merge, while collapsing one
# person's per-frame drift (blur/angle/lighting). Validated offline against
# human-tagged identities (benchmarks/eval_tagged_clustering.py): precision
# 1.000, recall 0.969, ~1.9 clusters/person vs 8.17 single-stage.
# Invariant: INTRA_CLUSTER_COS <= CLUSTER_COS.
INTRA_CLUSTER_COS = 0.35
MERGE_COS = 0.50            # clique auto-merge: EVERY person-pair in a group must be >= this
# Review suggestions: rank CONFIRMED people whose representative is at least this
# similar to an unreviewed cluster's centroid. Strictly below ASSIGN_COS (those
# faces are already auto-assigned by assign_online and never reach review).
# Defaults pending the per-library diagnostic; validate via benchmarks/.
SUGGEST_COS = 0.32          # floor: surface a confirmed-person match >= this
SUGGEST_LIKELY_COS = 0.38   # score >= this -> "likely", else "possible"
SUGGEST_TOP_K = 3           # max ranked suggestions per cluster
SUGGEST_PATH_BOOST = 0.03   # corroboration boost within the same face-confidence band
REP_K = 3                   # KMeans modes (representatives) kept per person
REP_MIN_SUPPORT = 2         # drop a representative mode with fewer than this many faces (noise)
MERGE_WARN_P = 5000         # warn-log before the O(P^2) merge scan above this many persons
HDBSCAN_MIN_CLUSTER_SIZE = 2
# Spec §7 suggested min_samples=1, but with sklearn HDBSCAN that enables
# single-linkage chaining which absorbs outliers into the nearest cluster —
# i.e. it MANUFACTURES false merges, the exact failure the spec warns against
# ("a false merge silently mixes two people and is NOT noticed; favor splitting").
# None (= min_cluster_size) is more conservative: it rejects borderline points as
# noise rather than chaining them. More noise is the right price for fewer false
# merges in face clustering. Revisit via per-library self-tuning later.
HDBSCAN_MIN_SAMPLES = None

# Reference-image search thresholds (named separately from ASSIGN_COS/SUGGEST_*
# so calibration can move them independently of the in-video assignment paths).
REF_STRONG = 0.45    # score >= this -> "strong" match
REF_LIKELY = 0.38    # score >= this -> "likely" match
REF_FLOOR = 0.32     # drop clusters scoring below this
