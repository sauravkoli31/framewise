"""Accuracy collection for the model benchmark: LFW verification (pairs) and
labeled-folder verification + clustering. Detection/alignment is done once per
unique image (model-independent) and cached; each model embeds the crops."""
from pathlib import Path

import cv2
import numpy as np

from framewise.faces.cluster_config import CLUSTER_COS
from framewise.faces.core import greedy_threshold_labels

from metrics import evaluate
from verification import verification_metrics

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp"}


def all_pairs_cosines(embs, labels):
    """Cosines and same/different labels for every i<j pair. embs are
    L2-normalized so cosine == dot. Returns (cosines, pair_labels) arrays."""
    embs = np.asarray(embs, np.float32)
    labels = np.asarray(labels)
    cos, pl = [], []
    for i in range(len(embs)):
        for j in range(i + 1, len(embs)):
            cos.append(float(np.dot(embs[i], embs[j])))
            pl.append(1 if labels[i] == labels[j] else 0)
    return np.asarray(cos), np.asarray(pl, int)


def _crop_cache_get(cache, detector, path):
    path = Path(path)
    if path in cache:
        return cache[path]
    img = cv2.imread(str(path))
    crop = detector.best_crop(img) if img is not None else None
    cache[path] = crop
    return crop


def lfw_metrics(detector, rec, base, pairs, folds, crop_cache):
    """Embed both images of each LFW pair with `rec`; verification metrics over
    the 10-fold protocol. Pairs with an undetectable face are skipped+counted."""
    from lfw import image_path

    cos, labels, fld, skipped = [], [], [], 0
    for (nA, iA, nB, iB, label), fold in zip(pairs, folds):
        cA = _crop_cache_get(crop_cache, detector, image_path(base, nA, iA))
        cB = _crop_cache_get(crop_cache, detector, image_path(base, nB, iB))
        if cA is None or cB is None:
            skipped += 1
            continue
        eA, eB = rec.embed(cA), rec.embed(cB)
        cos.append(float(np.dot(eA, eB))); labels.append(label); fld.append(fold)
    m = verification_metrics(np.asarray(cos), np.asarray(labels), folds=np.asarray(fld))
    m["skipped_pairs"] = skipped
    return m


def load_labeled(detector, root):
    """Walk root/<person>/<img>; return (crops, int_labels, label_names).
    Highest-scoring face per image; images with no face are skipped."""
    root = Path(root)
    crops, labels, names = [], [], []
    for person_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        label = len(names)
        names.append(person_dir.name)
        for img_path in sorted(person_dir.iterdir()):
            if img_path.suffix.lower() not in IMG_EXTS:
                continue
            img = cv2.imread(str(img_path))
            crop = detector.best_crop(img) if img is not None else None
            if crop is not None:
                crops.append(crop); labels.append(label)
    return crops, labels, names


def labeled_metrics(rec, crops, labels, cluster_cos=CLUSTER_COS):
    """Verification (all-pairs) + clustering quality (greedy_threshold_labels vs
    labels) for one recognizer on a labeled crop set."""
    embs = np.stack([rec.embed(c) for c in crops]) if crops else np.zeros((0, 1))
    cos, pl = all_pairs_cosines(embs, labels)
    ver = verification_metrics(cos, pl)
    pred = greedy_threshold_labels(embs, cluster_cos, 2) if len(embs) else []
    clu = evaluate(np.asarray(labels), np.asarray(pred))
    clu["cluster_cos"] = cluster_cos
    return {"verification": ver, "clustering": clu, "n_faces": int(len(embs))}
