"""Synthetic labeled face-embedding datasets.

One mean direction per identity on the unit sphere + intra-class Gaussian
noise, mimicking how real face embeddings cluster (within-identity cosine
~1/(1+noise^2), cross-identity ~0 in 512-dim). Deterministic via explicit
seed; license-clean by construction — no face data involved."""
from pathlib import Path

import numpy as np

DIM = 512


def synthetic_identities(n_identities: int, faces_per_identity: int,
                         intra_noise: float, seed: int,
                         dim: int = DIM) -> tuple[np.ndarray, np.ndarray]:
    """Returns (embeddings (N, dim) float32 L2-normalized, labels (N,) int64).
    intra_noise ~0.4 gives tight identities (within-cos ~0.85), ~1.0 gives
    heavily overlapping ones (within-cos ~0.5, near CLUSTER_COS territory)."""
    rng = np.random.default_rng(seed)
    means = rng.normal(size=(n_identities, dim))
    means /= np.linalg.norm(means, axis=1, keepdims=True)
    vecs, labels = [], []
    for i in range(n_identities):
        noise = rng.normal(scale=intra_noise / np.sqrt(dim),
                           size=(faces_per_identity, dim))
        v = means[i] + noise
        v /= np.linalg.norm(v, axis=1, keepdims=True)
        vecs.append(v)
        labels.extend([i] * faces_per_identity)
    return (np.concatenate(vecs).astype(np.float32),
            np.asarray(labels, dtype=np.int64))


def load_npz(path: str | Path) -> tuple[np.ndarray, np.ndarray]:
    """Load a real labeled dataset prepared offline: arrays `embeddings`
    (N, DIM) float32 L2-normalized and `labels` (N,) int. Never commit real
    datasets — license-clean sources only, same policy as fixtures/."""
    data = np.load(Path(path))
    return data["embeddings"], data["labels"]
