"""Pure face-identity algorithms: arrays in, labels/arrays out.

THE SEAM: this module must stay runnable with no database — no SQLAlchemy and
no DB-model imports (guarded by test_core_module_stays_pure, which greps this
source — keep those module names out of comments here too). The backend
wraps these functions with DB orchestration (cluster.py, medoids.py, merge.py);
benchmarks/ feeds them labeled embedding matrices directly. All embedding rows
are L2-normalized float32, so cosine == dot."""
import numpy as np


def greedy_threshold_labels(mat: np.ndarray, threshold: float, min_cluster_size: int) -> list[int]:
    """Greedy single-pass grouping: each row joins the existing group whose
    running centroid it is most similar to, if that cosine >= threshold; else it
    seeds a new group. Membership is against the aggregate centroid (NOT any
    single member), so it does not chain distinct identities the way single-
    linkage does. Groups smaller than min_cluster_size become noise (-1).
    Returns a label per row (contiguous 0..K-1 for kept groups, -1 for noise)."""
    members: list[list[int]] = []
    sums: list[np.ndarray] = []
    assign: list[int] = [-1] * len(mat)
    for i in range(len(mat)):
        vec = mat[i]
        best, best_sim = -1, threshold
        for g in range(len(sums)):
            centroid = sums[g]
            sim = float(vec @ centroid) / (float(np.linalg.norm(centroid)) or 1.0)
            if sim >= best_sim:
                best, best_sim = g, sim
        if best == -1:
            sums.append(vec.copy()); members.append([i]); assign[i] = len(sums) - 1
        else:
            sums[best] = sums[best] + vec; members[best].append(i); assign[i] = best
    # keep only groups >= min_cluster_size, renumber contiguously, rest -> -1
    labels = [-1] * len(mat)
    nxt = 0
    for g, mem in enumerate(members):
        if len(mem) >= min_cluster_size:
            for idx in mem:
                labels[idx] = nxt
            nxt += 1
    return labels
