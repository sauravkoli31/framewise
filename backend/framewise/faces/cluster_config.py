# Shippable clustering defaults. ASSIGN/CLUSTER/MERGE are DEFAULTS pending the
# Task-1 diagnostic on the real library; set MERGE_COS from operating_points
# .suggested_merge_cos (FAR=1%) before merge. Invariant: MERGE_COS >= CLUSTER_COS.
ASSIGN_COS = 0.45           # online: assign a face to a person if max-over-reps cosine >= this
CLUSTER_COS = 0.45          # batch grouping: a face joins a group iff cosine to centroid >= this
MERGE_COS = 0.50            # clique auto-merge: EVERY person-pair in a group must be >= this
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
