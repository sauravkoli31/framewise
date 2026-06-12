# Benchmarks

Offline evaluation harness for the face-identity algorithms in
`backend/framewise/faces/core.py`. Runs the SAME pure functions the backend
uses in production — no database, no API, no fixtures.

## Setup (reuses the backend venv)

    cd backend && . .venv/bin/activate && pip install -e ".[ml,dev]" && cd ..

## Run

    make bench-clustering        # CLUSTER_COS sweep over synthetic datasets
    make test-benchmarks         # harness self-tests

Results land in `benchmarks/results/` (gitignored).

## Datasets

`datasets.py` generates synthetic labeled embeddings: one mean direction per
identity on the unit sphere plus intra-class Gaussian noise — deterministic
(explicit seed) and license-clean by construction (no face data involved).

To benchmark real embeddings, prepare an `.npz` with `embeddings`
(N, 512) float32 L2-normalized rows and `labels` (N,) int, and load it with
`datasets.load_npz`. Keep real datasets OUT of git; only license-clean /
public-domain sources, same policy as `fixtures/`.
