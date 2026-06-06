# Shippable clustering defaults (spec §7). Overridable per call; per-library
# self-tuning from user merge/split pairs is a later refinement.
ASSIGN_COS = 0.50           # online: assign a new face to a person if cosine >= this
HDBSCAN_MIN_CLUSTER_SIZE = 3
HDBSCAN_MIN_SAMPLES = None  # None -> sklearn default: equals min_cluster_size (tighter noise rejection)
