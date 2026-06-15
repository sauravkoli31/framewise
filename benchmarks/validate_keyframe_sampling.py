"""Validate keyframe-anchored detection-frame sampling against the live
baseline DB (the run that produced the original face set).

For a sample of videos, compare the NEW `sample_detection_frames` +
LocalBackend detection against the baseline's stored faces:
  - faces per video (are we detecting roughly the same faces?)
  - within-video cluster count (a backend-independent proxy for "distinct
    people visible in this video", using the production greedy threshold)
  - sample + detect wall-time (the speed win)

Detection runs locally (LocalBackend) on purpose: frame SELECTION is what's
under test, and detection output is a deterministic function of the frames +
model regardless of where inference runs, so this needs no remote GPU box.

Usage (from backend/ venv active, run from repo root or backend/):
    python benchmarks/validate_keyframe_sampling.py \
        --baseline-db ~/.framewise-remote/data/framewise.db \
        --data-dir /tmp/kf-validate --videos 25 [--seed 0]

Results print as a table and are written to results/keyframe_validation.json.
"""
import argparse
import json
import sqlite3
import time
from pathlib import Path

import cv2
import numpy as np

from framewise.contracts.embeddings import unpack_embedding
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.faces import cluster_config as cfg
from framewise.faces.core import greedy_threshold_labels
from framewise.faces.inference import LocalBackend
from framewise.media.frames import sample_detection_frames


def within_video_cluster_count(mat: np.ndarray) -> int:
    """Distinct people proxy: greedy threshold grouping over one video's face
    embeddings, counting non-noise clusters. Same algo/threshold as production
    batch grouping so baseline vs new are apples-to-apples."""
    if len(mat) == 0:
        return 0
    labels = greedy_threshold_labels(
        mat, threshold=cfg.CLUSTER_COS,
        min_cluster_size=cfg.HDBSCAN_MIN_CLUSTER_SIZE)
    return len({lbl for lbl in labels if lbl >= 0})


def _baseline_rows(db: Path, sample: int, seed: int):
    """Return [(video_id, abs_path, duration, baseline_face_count)] for a
    deterministic sample of videos that have at least one baseline face."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = con.execute(
            "SELECT v.id, v.abs_path, v.duration, COUNT(f.id) AS nfaces "
            "FROM videos v JOIN faces f ON f.video_id = v.id "
            "WHERE v.duration IS NOT NULL "
            "GROUP BY v.id HAVING nfaces > 0 ORDER BY v.id").fetchall()
    finally:
        con.close()
    rng = np.random.default_rng(seed)
    idx = rng.permutation(len(rows))[:sample]
    return [rows[i] for i in sorted(idx)]


def _baseline_embeddings(db: Path, video_id: int) -> np.ndarray:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        blobs = con.execute(
            "SELECT embedding FROM faces WHERE video_id = ?", (video_id,)).fetchall()
    finally:
        con.close()
    if not blobs:
        return np.empty((0, 512), dtype=np.float32)
    return np.stack([unpack_embedding(b[0]) for b in blobs])


def _new_run(abs_path: str, duration: float, data_dir: Path, backend: LocalBackend):
    """Run NEW sampling + local detection; return (faces_matrix, sample_s, detect_s)."""
    t0 = time.perf_counter()
    frames = sample_detection_frames(Path(abs_path), duration, data_dir)
    sample_s = time.perf_counter() - t0

    imgs = []
    for _, sha in frames:
        img = cv2.imread(str(artifact_path(data_dir, ArtifactKind.DETECTION, sha)))
        if img is not None:
            imgs.append(img)
    t1 = time.perf_counter()
    results = backend.process_frames(imgs) if imgs else []
    detect_s = time.perf_counter() - t1

    embs = [r.embedding for frame in results for r in frame]
    mat = np.stack(embs) if embs else np.empty((0, 512), dtype=np.float32)
    return mat, sample_s, detect_s


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline-db", required=True, type=Path)
    ap.add_argument("--data-dir", required=True, type=Path)
    ap.add_argument("--videos", type=int, default=25)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path, default=Path("results/keyframe_validation.json"))
    args = ap.parse_args()
    args.data_dir.mkdir(parents=True, exist_ok=True)

    backend = LocalBackend()
    rows = _baseline_rows(args.baseline_db, args.videos, args.seed)
    out = []
    print(f"{'video':40s} {'base_f':>7s} {'new_f':>6s} {'base_c':>7s} "
          f"{'new_c':>6s} {'samp_s':>7s} {'det_s':>6s}")
    for vid, abs_path, duration, base_faces in rows:
        if not Path(abs_path).exists():
            print(f"{Path(abs_path).name[:40]:40s}  MISSING FILE")
            continue
        base_c = within_video_cluster_count(_baseline_embeddings(args.baseline_db, vid))
        mat, samp_s, det_s = _new_run(abs_path, duration, args.data_dir, backend)
        new_c = within_video_cluster_count(mat)
        rec = {"video_id": vid, "name": Path(abs_path).name,
               "baseline_faces": int(base_faces), "new_faces": int(len(mat)),
               "baseline_clusters": base_c, "new_clusters": new_c,
               "sample_s": round(samp_s, 2), "detect_s": round(det_s, 2)}
        out.append(rec)
        print(f"{rec['name'][:40]:40s} {base_faces:7d} {len(mat):6d} "
              f"{base_c:7d} {new_c:6d} {samp_s:7.2f} {det_s:6.2f}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=2))
    if out:
        def agg(k):
            return sum(r[k] for r in out)
        print(f"\nTOTAL  baseline_faces={agg('baseline_faces')} "
              f"new_faces={agg('new_faces')}  "
              f"baseline_clusters={agg('baseline_clusters')} "
              f"new_clusters={agg('new_clusters')}  "
              f"sample_s={agg('sample_s'):.1f} detect_s={agg('detect_s'):.1f}")
    print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()
