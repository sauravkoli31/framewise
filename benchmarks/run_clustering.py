"""CLUSTER_COS threshold sweep for greedy centroid-threshold clustering.

Runs framewise.faces.core.greedy_threshold_labels — the exact production
function — over synthetic labeled scenarios and reports pairwise
precision/recall/F1, ARI, noise rate, and cluster counts per threshold.

Usage (from benchmarks/):
    python run_clustering.py [--thresholds 0.30,0.45,0.60] [--out results/clustering.json]
"""
import argparse
import json
from pathlib import Path

import numpy as np

from framewise.faces.core import greedy_threshold_labels

from datasets import synthetic_identities
from metrics import evaluate

# name: (n_identities, faces_per_identity, intra_noise, seed)
SCENARIOS = {
    "easy-tight":       (10, 20, 0.4, 0),
    "moderate":         (20, 10, 0.7, 1),
    "hard-overlapping": (30,  8, 1.0, 2),
    "small-families":   ( 5, 40, 0.6, 3),
}


def run(thresholds, min_cluster_size=2):
    results = []
    for name, (n_id, fpi, noise, seed) in SCENARIOS.items():
        X, y = synthetic_identities(n_id, fpi, noise, seed)
        # add lone-face identities: must fall out as noise, not pollute clusters
        lone_x, lone_y = synthetic_identities(5, 1, noise, seed + 100)
        X = np.concatenate([X, lone_x])
        y = np.concatenate([y, lone_y + n_id])
        for t in thresholds:
            labels = greedy_threshold_labels(X, threshold=t,
                                             min_cluster_size=min_cluster_size)
            results.append({"scenario": name, "threshold": t,
                            "true_identities": n_id + 5, **evaluate(y, labels)})
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--thresholds", default="0.30,0.35,0.40,0.45,0.50,0.55,0.60")
    ap.add_argument("--out", default="results/clustering.json")
    args = ap.parse_args()
    results = run([float(t) for t in args.thresholds.split(",") if t.strip()])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2))
    hdr = (f"{'scenario':<18} {'thr':>5} {'prec':>6} {'rec':>6} {'f1':>6} "
           f"{'ari':>6} {'noise':>6} {'k':>5} {'true':>5}")
    print(hdr)
    print("-" * len(hdr))
    for r in results:
        print(f"{r['scenario']:<18} {r['threshold']:>5.2f} {r['precision']:>6.3f} "
              f"{r['recall']:>6.3f} {r['f1']:>6.3f} {r['ari']:>6.3f} "
              f"{r['noise_rate']:>6.3f} {r['n_clusters']:>5} {r['true_identities']:>5}")
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
