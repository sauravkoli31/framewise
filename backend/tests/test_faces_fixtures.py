import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "fixtures" / "faces"


def test_face_labels_present():
    labels = json.loads((ROOT / "labels.json").read_text())
    ids = {r["identity"] for r in labels}
    assert len(ids) >= 2
    assert all((ROOT / r["file"]).exists() for r in labels)
    # at least 2 images per identity
    counts = {}
    for r in labels:
        counts[r["identity"]] = counts.get(r["identity"], 0) + 1
    assert all(c >= 2 for c in counts.values())
