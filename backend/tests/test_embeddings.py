import numpy as np
import pytest

from framewise.contracts.embeddings import (
    embedding_array,
    embedding_vector,
    l2_normalize,
)


def test_embedding_vector_returns_normalized_float_values():
    value = np.arange(1, 513, dtype=np.float64)
    stored = embedding_vector(value)
    assert isinstance(stored, list)
    assert len(stored) == 512
    assert np.asarray(stored).dtype == np.float64
    assert np.linalg.norm(np.asarray(stored, np.float32)) == pytest.approx(1.0)


def test_embedding_array_returns_owned_float32_array():
    stored = embedding_vector(np.arange(1, 513, dtype=np.float32))
    result = embedding_array(stored)
    assert result.shape == (512,)
    assert result.dtype == np.float32
    assert result.flags.owndata


@pytest.mark.parametrize(
    "bad",
    [
        np.ones(511, dtype=np.float32),
        np.zeros(512, dtype=np.float32),
        np.full(512, np.nan, dtype=np.float32),
        np.full(512, np.inf, dtype=np.float32),
    ],
)
def test_embedding_vector_rejects_invalid_values(bad):
    with pytest.raises(ValueError):
        embedding_vector(bad)


def test_l2_normalize_unit_norm():
    value = np.array([3.0, 4.0] + [0.0] * 510, dtype=np.float32)
    normalized = l2_normalize(value)
    assert np.linalg.norm(normalized) == pytest.approx(1.0)


def test_l2_normalize_zero_vector_remains_safe_for_clustering_math():
    result = l2_normalize(np.zeros(512, dtype=np.float32))
    assert np.all(result == 0)
