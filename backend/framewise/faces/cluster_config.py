# Shippable clustering defaults (spec §7). Overridable per call; per-library
# self-tuning from user merge/split pairs is a later refinement.
ASSIGN_COS = 0.50           # online: assign a new face to a person if cosine >= this
CLUSTER_COS = 0.50          # batch grouping: a face joins a group iff cosine to the
                            # group centroid >= this (no single-linkage chaining)
HDBSCAN_MIN_CLUSTER_SIZE = 3
# Spec §7 suggested min_samples=1, but with sklearn HDBSCAN that enables
# single-linkage chaining which absorbs outliers into the nearest cluster —
# i.e. it MANUFACTURES false merges, the exact failure the spec warns against
# ("a false merge silently mixes two people and is NOT noticed; favor splitting").
# None (= min_cluster_size) is more conservative: it rejects borderline points as
# noise rather than chaining them. More noise is the right price for fewer false
# merges in face clustering. Revisit via per-library self-tuning later.
HDBSCAN_MIN_SAMPLES = None
