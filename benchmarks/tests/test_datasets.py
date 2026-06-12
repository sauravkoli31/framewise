import numpy as np

from datasets import load_npz, synthetic_identities


def test_shapes_and_unit_norm():
    X, y = synthetic_identities(n_identities=5, faces_per_identity=4,
                                intra_noise=0.5, seed=0)
    assert X.shape == (20, 512) and X.dtype == np.float32
    assert y.shape == (20,)
    assert np.array_equal(y, np.repeat(np.arange(5), 4))   # block order is a contract
    assert np.allclose(np.linalg.norm(X, axis=1), 1.0, atol=1e-5)


def test_deterministic_for_same_seed():
    a, _ = synthetic_identities(3, 3, 0.5, seed=1)
    b, _ = synthetic_identities(3, 3, 0.5, seed=1)
    assert np.array_equal(a, b)


def test_within_identity_tighter_than_cross():
    X, y = synthetic_identities(4, 6, intra_noise=0.4, seed=0)
    sims = X @ X.T
    same = sims[np.equal.outer(y, y) & ~np.eye(len(y), dtype=bool)]
    diff = sims[~np.equal.outer(y, y)]
    assert same.min() > diff.max()


def test_load_npz_roundtrip(tmp_path):
    X, y = synthetic_identities(2, 3, 0.5, seed=0)
    p = tmp_path / "d.npz"
    np.savez(p, embeddings=X, labels=y)
    X2, y2 = load_npz(p)
    assert np.array_equal(X, X2) and np.array_equal(y, y2)
