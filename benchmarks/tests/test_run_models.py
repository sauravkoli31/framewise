import numpy as np

from run_models import measure_speed, parity


class FakeRec:
    actual_backend = "FakeEP"

    def embed(self, crop):
        return np.ones(4, np.float32) / 2.0   # already unit-norm


def test_measure_speed_shapes():
    crops = [np.zeros((112, 112, 3), np.uint8) for _ in range(5)]
    stats, embs = measure_speed(FakeRec(), crops)
    assert stats["embeds_per_s"] > 0
    assert stats["actual_backend"] == "FakeEP"
    assert embs.shape == (5, 4)


def test_parity_identical_is_one():
    a = np.tile(np.array([1.0, 0, 0, 0], np.float32), (3, 1))
    out = parity(a, a.copy())
    assert out["cosine_mean"] == 1.0
    assert out["cosine_min"] == 1.0
