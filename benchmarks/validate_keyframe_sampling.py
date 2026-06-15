"""Validate keyframe-anchored detection-frame sampling against the live
baseline DB (the run that produced the original face set).

For a sample of videos, compare the NEW `sample_detection_frames` +
LocalBackend detection against the baseline's stored faces:
  - IDENTITY RECALL (the gate): of the distinct people the baseline found in a
    video, what fraction does the new (sparser) face set still capture at least
    once (cosine >= the production assign threshold to the baseline centroid)?
    This directly answers "did the sparser sampling drop a real person?" and is
    immune to clustering fragmentation.
  - faces per video (sanity on detection volume)
  - within-video cluster count (fragmentation-noisy; context only)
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
    batch grouping so baseline vs new are apples-to-apples.

    NOTE: this count is fragmentation-sensitive (one person split by angle/
    lighting inflates it, and the inflation scales with face count), so it is
    NOT a reliable people-loss signal across runs with very different face
    counts. Kept for context only — `identity_recall` is the real gate."""
    if len(mat) == 0:
        return 0
    labels = greedy_threshold_labels(
        mat, threshold=cfg.CLUSTER_COS,
        min_cluster_size=cfg.HDBSCAN_MIN_CLUSTER_SIZE)
    return len({lbl for lbl in labels if lbl >= 0})


def baseline_people_centroids(mat: np.ndarray, *, threshold: float,
                              min_support: int) -> np.ndarray:
    """L2-normalized centroids of the distinct people in one video's baseline
    embeddings: greedy-cluster, keep clusters with >= min_support faces, return
    one centroid per kept cluster (K, 512). Fragmentation is harmless here —
    fragments of the same real person yield near-identical centroids that a
    single new face recalls together (see `identity_recall`)."""
    dim = mat.shape[1] if mat.ndim == 2 and mat.shape[0] else 512
    if len(mat) == 0:
        return np.empty((0, dim), dtype=np.float32)
    labels = greedy_threshold_labels(mat, threshold=threshold,
                                     min_cluster_size=min_support)
    cents = []
    for lbl in sorted({lbl for lbl in labels if lbl >= 0}):
        members = mat[[i for i, x in enumerate(labels) if x == lbl]]
        c = members.mean(axis=0)
        norm = float(np.linalg.norm(c))
        if norm > 0:
            cents.append((c / norm).astype(np.float32))
    return np.stack(cents) if cents else np.empty((0, dim), dtype=np.float32)


def identity_recall(baseline_centroids: np.ndarray, new_mat: np.ndarray, *,
                    threshold: float) -> float:
    """Fraction of baseline people whose centroid is matched (cosine >=
    threshold) by at least one face in the new set. This is the people-loss
    gate: it asks 'did the sparser frame set still capture everyone the
    baseline found?', and is immune to fragmentation (duplicate centroids of
    one person are all recalled by the same new face). 1.0 when the baseline
    found no people; 0.0 when the new set is empty but the baseline had people."""
    if len(baseline_centroids) == 0:
        return 1.0
    if len(new_mat) == 0:
        return 0.0
    sims = baseline_centroids @ new_mat.T          # (K, N_new) cosine (rows unit-norm)
    hits = int((sims.max(axis=1) >= threshold).sum())
    return hits / len(baseline_centroids)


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
    print(f"{'video':40s} {'base_f':>7s} {'new_f':>6s} {'base_p':>6s} "
          f"{'recall':>7s} {'base_c':>6s} {'new_c':>5s} {'samp_s':>7s} {'det_s':>6s}")
    for vid, abs_path, duration, base_faces in rows:
        if not Path(abs_path).exists():
            print(f"{Path(abs_path).name[:40]:40s}  MISSING FILE")
            continue
        base_emb = _baseline_embeddings(args.baseline_db, vid)
        base_c = within_video_cluster_count(base_emb)
        centroids = baseline_people_centroids(
            base_emb, threshold=cfg.CLUSTER_COS, min_support=cfg.HDBSCAN_MIN_CLUSTER_SIZE)
        mat, samp_s, det_s = _new_run(abs_path, duration, args.data_dir, backend)
        new_c = within_video_cluster_count(mat)
        recall = identity_recall(centroids, mat, threshold=cfg.ASSIGN_COS)
        rec = {"video_id": vid, "name": Path(abs_path).name,
               "baseline_faces": int(base_faces), "new_faces": int(len(mat)),
               "baseline_people": int(len(centroids)),
               "recalled": int(round(recall * len(centroids))),
               "identity_recall": round(recall, 3),
               "baseline_clusters": base_c, "new_clusters": new_c,
               "sample_s": round(samp_s, 2), "detect_s": round(det_s, 2)}
        out.append(rec)
        print(f"{rec['name'][:40]:40s} {base_faces:7d} {len(mat):6d} "
              f"{len(centroids):6d} {recall:6.0%} {base_c:6d} {new_c:5d} "
              f"{samp_s:7.2f} {det_s:6.2f}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=2))
    if out:
        def agg(k):
            return sum(r[k] for r in out)
        people = agg("baseline_people")
        recalled = agg("recalled")
        overall = (recalled / people) if people else 1.0
        print(f"\nTOTAL  baseline_faces={agg('baseline_faces')} "
              f"new_faces={agg('new_faces')}\n"
              f"       baseline_people={people} recalled={recalled} "
              f"IDENTITY_RECALL={overall:.1%}\n"
              f"       baseline_clusters={agg('baseline_clusters')} "
              f"new_clusters={agg('new_clusters')} "
              f"(fragmentation-noisy, context only)\n"
              f"       sample_s={agg('sample_s'):.1f} detect_s={agg('detect_s'):.1f}")
    print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()
