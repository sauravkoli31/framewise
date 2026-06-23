"""Read-only evaluation of single-stage vs two-stage face clustering against
real human-tagged identities in the live Framewise database.

Run command (from repo root):
    cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && \
    . .venv/bin/activate && \
    set -a && . ./.env && set +a && \
    python ../benchmarks/eval_tagged_clustering.py

The script NEVER writes to the database — it opens a read-only connection
(autocommit=False, no ORM mutations) and SELECTs only.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

# Allow importing both `framewise` (backend package) and `benchmarks` helpers.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND = _REPO_ROOT / "backend"
_BENCHMARKS = _REPO_ROOT / "benchmarks"
for _p in [str(_BACKEND), str(_BENCHMARKS)]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np
from sqlalchemy import create_engine, text

from framewise.config import get_settings
from framewise.contracts.embeddings import unpack_embedding
from framewise.faces.cluster_config import CLUSTER_COS
from framewise.faces.core import greedy_threshold_labels, two_stage_labels

from metrics import evaluate  # benchmarks/metrics.py


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

_AUTO_PERSON_RE = re.compile(r"^Person \d+$")


def load_tagged_faces(engine) -> tuple[np.ndarray, np.ndarray, list[int]]:
    """Return (X, y, video_ids).

    Filters:
      - person_id IS NOT NULL
      - person.name does NOT match ^Person [0-9]+$  (human-tagged only)
      - quality_flags = 0
      - ignored = false
      - embedding IS NOT NULL
    """
    sql = text("""
        SELECT f.id, f.video_id, f.person_id, f.embedding
        FROM faces f
        JOIN people p ON p.id = f.person_id
        WHERE f.person_id IS NOT NULL
          AND f.quality_flags = 0
          AND f.ignored = false
          AND f.embedding IS NOT NULL
        ORDER BY f.id
    """)
    with engine.connect() as conn:
        rows = conn.execute(sql).fetchall()

    # Filter out auto-named persons
    with engine.connect() as conn:
        person_names_rows = conn.execute(text("SELECT id, name FROM people")).fetchall()
    person_names: dict[int, str] = {r[0]: r[1] for r in person_names_rows}

    filtered = [r for r in rows if not _AUTO_PERSON_RE.match(person_names.get(r[2], ""))]

    if not filtered:
        raise RuntimeError("No tagged faces found — check filters / DB connection.")

    face_ids = [r[0] for r in filtered]
    video_ids = [r[1] for r in filtered]
    person_ids = [r[2] for r in filtered]
    embeddings = [unpack_embedding(bytes(r[3])) for r in filtered]

    X = np.stack(embeddings).astype(np.float32)  # (N, 512)

    # Remap person_ids -> contiguous 0..M-1
    unique_persons = sorted(set(person_ids))
    pid_to_idx: dict[int, int] = {p: i for i, p in enumerate(unique_persons)}
    y = np.array([pid_to_idx[p] for p in person_ids], dtype=np.int64)

    print(f"Loaded {len(X)} tagged faces  |  {len(unique_persons)} human-tagged identities  "
          f"|  {len(set(video_ids))} videos")
    return X, y, video_ids


# ---------------------------------------------------------------------------
# Fragmentation stat
# ---------------------------------------------------------------------------

def avg_clusters_per_identity(y: np.ndarray, pred: list[int]) -> float:
    """For each true identity, count distinct predicted cluster labels (ignore -1);
    return the mean across identities."""
    pred_arr = np.array(pred)
    unique_ids = np.unique(y)
    counts = []
    for uid in unique_ids:
        mask = y == uid
        pred_for_id = pred_arr[mask]
        distinct = set(pred_for_id.tolist()) - {-1}
        counts.append(len(distinct) if distinct else 1)  # all noise = 1 fragment
    return float(np.mean(counts)) if counts else 0.0


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    settings = get_settings()
    print(f"Connecting to: {settings.database_url}")
    engine = create_engine(settings.database_url, echo=False)

    X, y, video_ids = load_tagged_faces(engine)
    n_true = int(np.unique(y).shape[0])

    runs: list[dict] = []

    # ---- single-stage baseline --------------------------------------------
    ss_pred = greedy_threshold_labels(X, threshold=CLUSTER_COS, min_cluster_size=2)
    ss_metrics = evaluate(y, ss_pred)
    ss_fragm = avg_clusters_per_identity(y, ss_pred)
    runs.append({
        "label": f"single-stage (thr={CLUSTER_COS})",
        **ss_metrics,
        "avg_clusters_per_id": ss_fragm,
    })

    # ---- two-stage sweeps -------------------------------------------------
    intra_thresholds = [0.30, 0.35, 0.40, 0.45]
    for intra in intra_thresholds:
        ts_pred = two_stage_labels(X, video_ids,
                                   intra_threshold=intra,
                                   cross_threshold=CLUSTER_COS,
                                   min_cluster_size=2)
        ts_metrics = evaluate(y, ts_pred)
        ts_fragm = avg_clusters_per_identity(y, ts_pred)
        runs.append({
            "label": f"two-stage (intra={intra:.2f}, cross={CLUSTER_COS})",
            **ts_metrics,
            "avg_clusters_per_id": ts_fragm,
        })

    # ---- Print table -------------------------------------------------------
    HDR = (f"{'method':<40} {'prec':>6} {'rec':>6} {'f1':>6} {'ari':>6} "
           f"{'k':>5} {'avg_c/id':>8} {'noise':>6}")
    SEP = "-" * len(HDR)
    print()
    print(f"True identities: {n_true}  |  Total tagged faces: {len(X)}")
    print()
    print(HDR)
    print(SEP)
    for r in runs:
        print(f"{r['label']:<40} {r['precision']:>6.3f} {r['recall']:>6.3f} "
              f"{r['f1']:>6.3f} {r['ari']:>6.3f} "
              f"{r['n_clusters']:>5} {r['avg_clusters_per_id']:>8.2f} "
              f"{r['noise_rate']:>6.3f}")
    print(SEP)
    print()
    print("Columns: prec=precision, rec=recall, f1=F1, ari=ARI, k=n_clusters,")
    print("         avg_c/id=avg predicted clusters per true identity (fragmentation),")
    print("         noise=noise_rate. Precision ~1.0 = no false merges (purity guardrail).")


if __name__ == "__main__":
    main()
