import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "fixtures"


def test_labels_present_and_well_formed():
    labels = json.loads((ROOT / "labels.json").read_text())
    assert len(labels) >= 12
    ids = {row["identity"] for row in labels}
    assert len(ids) >= 3
    for row in labels:
        assert (ROOT / row["file"]).exists()


def test_each_identity_has_multiple_variations():
    labels = json.loads((ROOT / "labels.json").read_text())
    counts: dict[str, int] = {}
    for row in labels:
        counts[row["identity"]] = counts.get(row["identity"], 0) + 1
    # clustering needs >1 sample per identity to have signal
    assert all(c >= 2 for c in counts.values())
