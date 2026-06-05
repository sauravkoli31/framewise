import numpy as np
import pytest
from framewise.contracts.embeddings import pack_embedding, unpack_embedding, l2_normalize


def test_roundtrip_is_float32_512():
    v = np.random.RandomState(0).randn(512).astype(np.float64)
    blob = pack_embedding(v)
    out = unpack_embedding(blob)
    assert out.dtype == np.float32
    assert out.shape == (512,)
    np.testing.assert_allclose(out, v.astype(np.float32), rtol=1e-6)


def test_l2_normalize_unit_norm():
    v = np.array([3.0, 4.0] + [0.0] * 510, dtype=np.float32)
    n = l2_normalize(v)
    assert abs(np.linalg.norm(n) - 1.0) < 1e-6
    assert abs(np.dot(n, n) - 1.0) < 1e-6  # cosine == dot for unit vectors


def test_l2_normalize_zero_vector_is_safe():
    z = np.zeros(512, dtype=np.float32)
    out = l2_normalize(z)
    assert np.all(out == 0)


def test_pack_rejects_wrong_shape():
    with pytest.raises(ValueError):
        pack_embedding(np.zeros(10, dtype=np.float32))
