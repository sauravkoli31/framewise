import numpy as np

from validate_keyframe_sampling import (
    baseline_people_centroids,
    identity_recall,
    within_video_cluster_count,
)


def _unit(i, dim=512):
    v = np.zeros(dim, dtype=np.float32)
    v[i] = 1.0
    return v


def test_within_video_cluster_count_groups_identical_vectors():
    # Two tight clusters of 3 identical unit vectors each -> 2 clusters.
    mat = np.stack([_unit(0)] * 3 + [_unit(1)] * 3)
    assert within_video_cluster_count(mat) == 2


def test_within_video_cluster_count_empty_is_zero():
    assert within_video_cluster_count(np.empty((0, 512), dtype=np.float32)) == 0


def test_baseline_people_centroids_one_per_supported_cluster():
    # Two people (3 faces each) -> 2 centroids; a lone singleton is dropped
    # (min_support=2) so it does not become a phantom person.
    mat = np.stack([_unit(0)] * 3 + [_unit(1)] * 3 + [_unit(2)])
    cents = baseline_people_centroids(mat, threshold=0.45, min_support=2)
    assert cents.shape == (2, 512)
    # centroids are unit-norm and aligned with the two cluster directions
    assert np.allclose(np.linalg.norm(cents, axis=1), 1.0, atol=1e-5)
    assert sorted(int(np.argmax(c)) for c in cents) == [0, 1]


def test_baseline_people_centroids_empty():
    cents = baseline_people_centroids(
        np.empty((0, 512), dtype=np.float32), threshold=0.45, min_support=2)
    assert cents.shape == (0, 512)


def test_identity_recall_full_partial_and_edges():
    centroids = np.stack([_unit(0), _unit(1)])
    # new set has only person 0 -> recall 0.5
    assert identity_recall(centroids, np.stack([_unit(0)] * 2), threshold=0.45) == 0.5
    # new set has both -> recall 1.0
    assert identity_recall(centroids, np.stack([_unit(0), _unit(1)]), threshold=0.45) == 1.0
    # no baseline people -> 1.0 (nothing to lose)
    assert identity_recall(np.empty((0, 512), dtype=np.float32),
                           np.stack([_unit(0)]), threshold=0.45) == 1.0
    # baseline had people but new set empty -> 0.0
    assert identity_recall(centroids, np.empty((0, 512), dtype=np.float32),
                           threshold=0.45) == 0.0


def test_identity_recall_is_immune_to_fragmentation():
    # Person 0 fragmented into 3 near-duplicate baseline centroids; a single
    # new face of person 0 recalls ALL of them -> recall 1.0, not 1/3.
    frag = np.stack([_unit(0), _unit(0), _unit(0)])
    assert identity_recall(frag, np.stack([_unit(0)]), threshold=0.45) == 1.0
