import numpy as np

from accuracy import all_pairs_cosines, labeled_metrics


class FakeRec:
    """Returns a fixed unit vector per label encoded in crop[0,0,0]."""
    dim = 4

    def embed(self, crop):
        label = int(crop[0, 0, 0])
        v = np.zeros(4, np.float32)
        v[label] = 1.0
        return v


def _crop(label):
    c = np.zeros((112, 112, 3), np.uint8)
    c[0, 0, 0] = label
    return c


def test_all_pairs_cosines_labels():
    embs = np.array([[1, 0], [1, 0], [0, 1]], np.float32)
    labels = np.array([0, 0, 1])
    cos, pl = all_pairs_cosines(embs, labels)
    # pairs: (0,1)->same cos1, (0,2)->diff cos0, (1,2)->diff cos0
    assert list(pl) == [1, 0, 0]
    assert cos[0] == 1.0 and cos[1] == 0.0


def test_labeled_metrics_perfect_separation():
    crops = [_crop(0), _crop(0), _crop(1), _crop(1)]
    labels = [0, 0, 1, 1]
    out = labeled_metrics(FakeRec(), crops, labels, cluster_cos=0.45)
    assert out["verification"]["accuracy"] == 1.0
    assert out["clustering"]["precision"] == 1.0
    assert out["clustering"]["recall"] == 1.0
