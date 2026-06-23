"""Unit tests for two_stage_labels — pure algorithm, no DB, no I/O.

Scenarios:
  (a) One identity split across 3 videos: single-stage at strict threshold
      fragments it; two-stage consolidates within each video then merges across.
  (b) Two distinct identities interleaved across videos: two-stage keeps them
      separated (no spurious chaining).
  (c) min_cluster_size: a lone single-face unit that matches nothing else
      becomes noise (-1) when min_cluster_size=2.
  (d) Determinism: identical input -> identical output on repeated calls.
"""
import numpy as np
import pytest

from framewise.contracts.embeddings import l2_normalize
from framewise.faces.core import greedy_threshold_labels, two_stage_labels


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _unit(v: list[float]) -> np.ndarray:
    return l2_normalize(np.array(v, dtype=np.float32))


def _noisy_cluster(center: np.ndarray, n: int, noise: float, seed: int) -> np.ndarray:
    """n L2-normalized vectors near `center` with Gaussian noise scale."""
    rng = np.random.default_rng(seed)
    dim = center.shape[0]
    vecs = center + rng.normal(scale=noise / np.sqrt(dim), size=(n, dim))
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    return (vecs / norms).astype(np.float32)


# ---------------------------------------------------------------------------
# (a) One identity across 3 videos — per-video averaging bridges the drift
# ---------------------------------------------------------------------------

def test_one_identity_three_videos_two_stage_consolidates():
    """Single identity drifts slightly between videos.
    At a strict threshold the raw per-face cross-video matrix may split into
    multiple clusters; two_stage first averages within each video (reducing
    noise), then merges the tighter centroids, yielding 1 cluster."""
    dim = 512
    rng = np.random.default_rng(42)

    # True center for the one identity
    center = l2_normalize(rng.normal(size=(dim,)).astype(np.float32))

    # Within each video the faces are very tight (low noise), but each video's
    # cluster is slightly offset from the others (medium inter-video drift).
    n_per_video = 8
    inter_noise = 0.30   # per-video centroid offset (creates cross-video spread)
    intra_noise = 0.05   # within-video face noise (very tight)

    videos_mats = []
    video_ids = []
    for v in range(3):
        # shift the center a bit per video
        vid_center = center + rng.normal(scale=inter_noise / np.sqrt(dim), size=(dim,)).astype(np.float32)
        vid_center = l2_normalize(vid_center)
        faces = _noisy_cluster(vid_center, n_per_video, intra_noise, seed=v * 100)
        videos_mats.append(faces)
        video_ids.extend([v] * n_per_video)

    mat = np.concatenate(videos_mats, axis=0)
    vids = video_ids

    # Two-stage: intra-threshold tight (captures within-video), cross more lenient
    ts_labels = two_stage_labels(mat, vids,
                                 intra_threshold=0.80,
                                 cross_threshold=0.50,
                                 min_cluster_size=2)
    n_clusters_two_stage = len(set(l for l in ts_labels if l != -1))

    # Sanity: single-stage at strict threshold on the raw matrix might split
    # (this is the scenario that motivated the algorithm).
    ss_labels = greedy_threshold_labels(mat, threshold=0.80, min_cluster_size=2)
    n_clusters_single_stage = len(set(l for l in ss_labels if l != -1))

    # Two-stage should consolidate better (fewer or equal clusters = less fragmentation)
    assert n_clusters_two_stage <= n_clusters_single_stage, (
        f"Expected two-stage ({n_clusters_two_stage}) <= single-stage "
        f"({n_clusters_single_stage}) clusters"
    )
    # All (or most) non-noise faces end up in one cluster under two-stage
    assert n_clusters_two_stage == 1, (
        f"Expected two-stage to yield 1 cluster for one identity, got {n_clusters_two_stage}"
    )


# ---------------------------------------------------------------------------
# (b) Two distinct identities interleaved across videos -> 2 clusters
# ---------------------------------------------------------------------------

def test_two_identities_interleaved_no_chaining():
    """Two well-separated identities each appear in the same videos.
    two_stage must keep them distinct — no false merging."""
    dim = 512
    rng = np.random.default_rng(7)

    # Two orthogonal-ish centers (far apart)
    c1 = l2_normalize(rng.normal(size=(dim,)).astype(np.float32))
    # Make c2 orthogonal to c1
    c2_raw = rng.normal(size=(dim,)).astype(np.float32)
    c2_raw -= c2_raw.dot(c1) * c1
    c2 = l2_normalize(c2_raw)

    # cosine similarity between centers should be near 0
    assert abs(float(c1 @ c2)) < 0.1

    n_per_vid = 5
    mat_rows, vids = [], []
    for vid in range(3):
        for center, _ in [(c1, 0), (c2, 1)]:
            faces = _noisy_cluster(center, n_per_vid, noise=0.15, seed=vid * 17 + _)
            mat_rows.append(faces)
            vids.extend([vid] * n_per_vid)

    mat = np.concatenate(mat_rows, axis=0)

    ts_labels = two_stage_labels(mat, vids,
                                 intra_threshold=0.65,
                                 cross_threshold=0.45,
                                 min_cluster_size=2)
    unique_clusters = set(l for l in ts_labels if l != -1)
    assert len(unique_clusters) == 2, (
        f"Expected exactly 2 clusters for 2 distinct identities, got {len(unique_clusters)}"
    )

    # Verify purity: all faces of identity 0 should share one cluster label,
    # all faces of identity 1 should share the other.
    labels_arr = np.array(ts_labels)
    # Rows 0..n_per_vid-1 of each video are identity 0; next n_per_vid are identity 1
    # mat_rows layout: [vid0_id0, vid0_id1, vid1_id0, vid1_id1, vid2_id0, vid2_id1]
    id0_rows = list(range(0, n_per_vid)) + list(range(n_per_vid * 2, n_per_vid * 3)) + list(range(n_per_vid * 4, n_per_vid * 5))
    id1_rows = list(range(n_per_vid, n_per_vid * 2)) + list(range(n_per_vid * 3, n_per_vid * 4)) + list(range(n_per_vid * 5, n_per_vid * 6))

    id0_clusters = set(labels_arr[id0_rows].tolist())
    id1_clusters = set(labels_arr[id1_rows].tolist())
    id0_clusters.discard(-1)
    id1_clusters.discard(-1)

    assert len(id0_clusters) == 1, f"Identity 0 should be in 1 cluster, got {id0_clusters}"
    assert len(id1_clusters) == 1, f"Identity 1 should be in 1 cluster, got {id1_clusters}"
    assert id0_clusters.isdisjoint(id1_clusters), "Identities must be in different clusters"


# ---------------------------------------------------------------------------
# (c) min_cluster_size: lone single-face unit -> noise
# ---------------------------------------------------------------------------

def test_lone_face_becomes_noise_with_min_cluster_size_2():
    """A single face in a video that matches nothing else should be noise (-1)
    when min_cluster_size=2."""
    dim = 512
    rng = np.random.default_rng(99)

    # A main cluster: identity A, 5 faces in video 0
    c_main = l2_normalize(rng.normal(size=(dim,)).astype(np.float32))
    main_faces = _noisy_cluster(c_main, 5, noise=0.10, seed=1)

    # A lone face in video 1 that is far from c_main
    lone_raw = rng.normal(size=(dim,)).astype(np.float32)
    lone_raw -= lone_raw.dot(c_main) * c_main  # orthogonalize
    lone = l2_normalize(lone_raw).reshape(1, -1)

    mat = np.concatenate([main_faces, lone], axis=0)
    vids = [0] * 5 + [1]

    ts_labels = two_stage_labels(mat, vids,
                                 intra_threshold=0.60,
                                 cross_threshold=0.45,
                                 min_cluster_size=2)

    # The lone face (last row) must be noise
    assert ts_labels[-1] == -1, f"Lone face must be noise, got label {ts_labels[-1]}"

    # The main cluster must survive
    main_labels = set(ts_labels[:5])
    main_labels.discard(-1)
    assert len(main_labels) >= 1, "Main cluster must have at least one kept group"
    assert all(l != -1 for l in ts_labels[:5]), "All main-cluster faces must be non-noise"


# ---------------------------------------------------------------------------
# (d) Determinism
# ---------------------------------------------------------------------------

def test_determinism():
    """Same input -> same output on repeated calls."""
    dim = 512
    rng = np.random.default_rng(0)
    mat = rng.normal(size=(30, dim)).astype(np.float32)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True)
    vids = [i % 5 for i in range(30)]

    result_a = two_stage_labels(mat, vids, intra_threshold=0.40,
                                cross_threshold=0.45, min_cluster_size=2)
    result_b = two_stage_labels(mat, vids, intra_threshold=0.40,
                                cross_threshold=0.45, min_cluster_size=2)
    assert result_a == result_b, "two_stage_labels must be deterministic"


# ---------------------------------------------------------------------------
# Edge: empty input
# ---------------------------------------------------------------------------

def test_empty_input():
    mat = np.zeros((0, 512), dtype=np.float32)
    assert two_stage_labels(mat, [], intra_threshold=0.45,
                            cross_threshold=0.45, min_cluster_size=2) == []


# ---------------------------------------------------------------------------
# Edge: single-video input (intra pass then cross is no-op)
# ---------------------------------------------------------------------------

def test_single_video_behaves_like_one_pass():
    """Single video: result should be equivalent to greedy within that video."""
    dim = 512
    rng = np.random.default_rng(5)
    c = l2_normalize(rng.normal(size=(dim,)).astype(np.float32))
    faces = _noisy_cluster(c, 6, noise=0.10, seed=10)
    mat = faces
    vids = [0] * 6

    ts_labels = two_stage_labels(mat, vids, intra_threshold=0.70,
                                 cross_threshold=0.45, min_cluster_size=2)
    # Should yield exactly 1 cluster (all in one group)
    unique = set(l for l in ts_labels if l != -1)
    assert len(unique) == 1, f"Expected 1 cluster for single tight group, got {len(unique)}"
