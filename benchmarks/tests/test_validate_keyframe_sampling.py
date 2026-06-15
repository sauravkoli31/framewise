import numpy as np

from validate_keyframe_sampling import within_video_cluster_count


def test_within_video_cluster_count_groups_identical_vectors():
    # Two tight clusters of 3 identical unit vectors each -> 2 clusters.
    a = np.zeros(512, dtype=np.float32); a[0] = 1.0
    b = np.zeros(512, dtype=np.float32); b[1] = 1.0
    mat = np.stack([a, a, a, b, b, b])
    assert within_video_cluster_count(mat) == 2


def test_within_video_cluster_count_empty_is_zero():
    assert within_video_cluster_count(np.empty((0, 512), dtype=np.float32)) == 0
