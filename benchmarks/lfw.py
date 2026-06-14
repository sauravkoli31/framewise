"""LFW (Labeled Faces in the Wild) verification protocol loader.

LFW images are real-person photos for RESEARCH benchmarking only. They are
downloaded locally and NEVER committed (gitignored under benchmarks/data/),
consistent with the fixtures/ license policy.

pairs.txt format (official): first line "<n_folds>\\t<n_per>"; then per fold
n_per MATCHED lines "name<TAB>i<TAB>j" followed by n_per MISMATCHED lines
"name1<TAB>i<TAB>name2<TAB>j". Image files live at
lfw-deepfunneled/<name>/<name>_<idx:04d>.jpg.
"""
import tarfile
import urllib.request
from pathlib import Path

IMAGES_URL = "http://vis-www.cs.umass.edu/lfw/lfw-deepfunneled.tgz"
PAIRS_URL = "http://vis-www.cs.umass.edu/lfw/pairs.txt"


def parse_pairs(text):
    """Returns (pairs, folds): pairs is a list of
    (nameA, idxA, nameB, idxB, label) with label 1=same / 0=different;
    folds[i] is the 0-based fold index of pairs[i]."""
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    n_folds, n_per = (int(x) for x in lines[0].split())
    pairs, folds, i = [], [], 1
    for fold in range(n_folds):
        for _ in range(n_per):                       # matched
            name, a, b = lines[i].split("\t"); i += 1
            pairs.append((name, int(a), name, int(b), 1)); folds.append(fold)
        for _ in range(n_per):                       # mismatched
            n1, a, n2, b = lines[i].split("\t"); i += 1
            pairs.append((n1, int(a), n2, int(b), 0)); folds.append(fold)
    return pairs, folds


def image_path(base, name, idx):
    return Path(base) / "lfw-deepfunneled" / name / f"{name}_{int(idx):04d}.jpg"


def ensure_lfw(base):
    """Download + extract LFW into `base` if absent. Returns the base Path."""
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    pairs = base / "pairs.txt"
    if not pairs.exists():
        print(f"downloading {PAIRS_URL} ...")
        urllib.request.urlretrieve(PAIRS_URL, pairs)
    if not (base / "lfw-deepfunneled").exists():
        tgz = base / "lfw-deepfunneled.tgz"
        if not tgz.exists():
            print(f"downloading {IMAGES_URL} (~170MB) ...")
            urllib.request.urlretrieve(IMAGES_URL, tgz)
        print("extracting images ...")
        with tarfile.open(tgz) as tf:
            tf.extractall(base, filter="data")   # safe extraction (no path traversal)
    return base


def load_pairs(base):
    """ensure_lfw + parse_pairs convenience. Returns (base, pairs, folds)."""
    base = ensure_lfw(base)
    pairs, folds = parse_pairs((base / "pairs.txt").read_text())
    return base, pairs, folds
