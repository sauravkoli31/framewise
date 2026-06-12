# Benchmarks

Offline evaluation harness for the face pipeline. `run_clustering.py` runs the
SAME pure functions the backend uses in production (`faces/core.py`) — no
database, no API, no fixtures. `run_pipeline.py` benchmarks the detect+embed
stage (insightface buffalo_l) on a real video across onnxruntime execution
providers (CPU vs CoreML on Apple Silicon), including cross-provider embedding
parity — cosine drift between providers feeds the clustering thresholds.

## Setup (reuses the backend venv)

    cd backend && . .venv/bin/activate && pip install -e ".[ml,dev]" && cd ..

## Run

    make bench-clustering        # CLUSTER_COS sweep over synthetic datasets
    make bench-pipeline VIDEO=/path/to/video.mov   # CPU vs CoreML detect+embed
    python make_charts.py        # dashboard PNG from results/pipeline.json
    python ../scripts/annotate_faces.py VIDEO.mov  # visual ref: boxed faces mp4
    make test-benchmarks         # harness self-tests

Results land in `benchmarks/results/` (gitignored). Videos passed to
bench-pipeline are read in place — never copied into the repo.

## Datasets

`datasets.py` generates synthetic labeled embeddings: one mean direction per
identity on the unit sphere plus intra-class Gaussian noise — deterministic
(explicit seed) and license-clean by construction (no face data involved).

To benchmark real embeddings, prepare an `.npz` with `embeddings`
(N, 512) float32 L2-normalized rows and `labels` (N,) int, and load it with
`datasets.load_npz`. Keep real datasets OUT of git; only license-clean /
public-domain sources, same policy as `fixtures/`.

Calibration note: synthetic cross-identity cosine is ~0 in 512-dim, so
thresholds 0.30-0.60 only bite when intra-class noise pushes within-identity
cosine into that range (the `hard-overlapping` scenario). Flat-1.0 rows mean
the scenario doesn't exercise the threshold — not that the threshold is
irrelevant on real embeddings. Scenario calibration against real data is a
follow-up.
