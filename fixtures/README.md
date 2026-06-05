# Test fixtures

Deterministic **synthetic** identities used by the test suite. No real faces —
no privacy or licensing concerns — so the generated images are committed for
reproducible CI.

- `gen_faces.py` — generates `clips/*.png` (4 identities × 6 variations) and
  `labels.json` mapping each image to its `person_*` identity.
- `labels.json` — `[{ "file": "clips/idN_vM.png", "identity": "person_N" }, ...]`

These are **structural** fixtures for Plan 0 (they exercise the labels schema and
file presence). Plan 2 swaps in a richer synthetic golden set for real
detector/embedder/clustering accuracy tests.

Regenerate:

```bash
cd backend && . .venv/bin/activate   # pillow is in the dev extras
python ../fixtures/gen_faces.py
```
