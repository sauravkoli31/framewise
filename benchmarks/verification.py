"""Face-verification metrics: ROC-AUC, accuracy at best threshold (optionally
the LFW 10-fold protocol), and TAR@FAR. Operates on cosine similarities of
L2-normalized embedding pairs and same(1)/different(0) labels."""
import numpy as np
from sklearn.metrics import roc_auc_score, roc_curve

FAR_TARGET = 1e-3  # standard LFW operating point


def best_threshold_accuracy(cosines: np.ndarray, labels: np.ndarray) -> tuple[float, float]:
    """Threshold that maximizes accuracy on (cosines, labels), and that
    accuracy. Candidates are midpoints between adjacent unique cosine values
    (plus sentinels just outside the observed range), so the chosen threshold
    generalises to unseen similarities rather than overfitting to exact values.
    Ties resolved toward the first-seen candidate."""
    cosines = np.asarray(cosines, dtype=np.float64)
    labels = np.asarray(labels)
    if len(cosines) == 0:
        return 0.0, 0.0
    uniq = np.unique(cosines)
    # midpoints between adjacent unique values; sentinels outside the range
    candidates = np.concatenate(
        [[uniq[0] - 0.01], (uniq[:-1] + uniq[1:]) / 2.0, [uniq[-1] + 0.01]]
    )
    best_acc, best_t = -1.0, float(candidates[0])
    for t in candidates:
        acc = float(((cosines >= t).astype(int) == labels).mean())
        if acc > best_acc:
            best_acc, best_t = acc, float(t)
    return best_acc, best_t


def _kfold_accuracy(cosines: np.ndarray, labels: np.ndarray, folds: np.ndarray) -> tuple[float, float, float]:
    """LFW protocol: for each fold, choose the threshold on the other folds,
    score the held-out fold. Returns (mean_acc, std_acc, mean_threshold)."""
    accs, thrs = [], []
    for f in np.unique(folds):
        test = folds == f
        train = ~test
        if not train.any():            # degenerate single-fold input
            train = test
        if len(np.unique(labels[train])) < 2:
            accs.append(float("nan"))
            thrs.append(float("nan"))
            continue
        _, t = best_threshold_accuracy(cosines[train], labels[train])
        accs.append(float(((cosines[test] >= t).astype(int) == labels[test]).mean()))
        thrs.append(t)
    return float(np.nanmean(accs)), float(np.nanstd(accs)), float(np.nanmean(thrs))


def _tar_at_far(cosines: np.ndarray, labels: np.ndarray) -> float:
    """TAR at FAR=FAR_TARGET via linear interpolation of the ROC curve."""
    fpr, tpr, _ = roc_curve(labels, cosines)
    return float(np.interp(FAR_TARGET, fpr, tpr))


def verification_metrics(cosines: np.ndarray, labels: np.ndarray, folds: np.ndarray | None = None) -> dict:
    """ROC-AUC, accuracy (k-fold if `folds` given, else single best threshold),
    TAR@FAR, and best threshold. Vacuously safe on empty / single-class input."""
    cosines = np.asarray(cosines, dtype=np.float64)
    labels = np.asarray(labels).astype(int)
    n = int(len(cosines))
    if n == 0 or len(np.unique(labels)) < 2:
        return {"auc": float("nan"), "accuracy": 0.0, "accuracy_std": 0.0,
                "tar_at_far_1e-3": 0.0, "threshold": 0.0, "n_pairs": n}
    if folds is not None:
        acc, acc_std, thr = _kfold_accuracy(cosines, labels, np.asarray(folds))
    else:
        acc, thr = best_threshold_accuracy(cosines, labels)
        acc_std = 0.0
    return {"auc": float(roc_auc_score(labels, cosines)),
            "accuracy": acc, "accuracy_std": acc_std,
            "tar_at_far_1e-3": _tar_at_far(cosines, labels),
            "threshold": thr, "n_pairs": n}
