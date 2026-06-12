"""Clustering quality metrics for labeled embedding benchmarks."""
import numpy as np
from sklearn.metrics import adjusted_rand_score


def _pair_count(counts) -> int:
    counts = np.asarray(counts, dtype=np.int64)
    return int((counts * (counts - 1) // 2).sum())


def evaluate(true_labels, pred_labels) -> dict:
    """Pairwise precision/recall/F1 + ARI + noise stats, vectorized via pair
    counts (no O(N^2) loop). Noise predictions (-1) are scored as singletons:
    a noise face pairs with nothing, so excess noise costs RECALL, never
    precision — matching the product bias (favor splitting; a false merge is
    silent and bad, per cluster_config.py).

    ARI is computed on the same noise-remapped labels (singletons slightly
    depress ARI vs dropping noise — intentional, consistent with P/R).

    n_clusters counts predicted non-noise clusters. Empty input scores as
    vacuously perfect (all 1.0)."""
    true = np.asarray(true_labels)
    pred = np.asarray(pred_labels).copy()
    noise = pred == -1
    noise_rate = float(noise.mean()) if len(pred) else 0.0
    n_clusters = int(len(np.unique(pred[~noise])))
    if noise.any():                       # uniquify noise into singleton labels
        pred[noise] = int(pred.max()) + 1 + np.arange(int(noise.sum()))
    _, ti = np.unique(true, return_inverse=True)
    _, pi = np.unique(pred, return_inverse=True)
    cont: dict[tuple[int, int], int] = {}
    for t, p in zip(ti.tolist(), pi.tolist()):
        cont[(t, p)] = cont.get((t, p), 0) + 1
    tp = _pair_count(list(cont.values()))
    fp = _pair_count(np.bincount(pi)) - tp
    fn = _pair_count(np.bincount(ti)) - tp
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1,
            "ari": float(adjusted_rand_score(ti, pi)),
            "noise_rate": noise_rate, "n_clusters": n_clusters}
