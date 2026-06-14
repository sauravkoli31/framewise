import numpy as np
import pytest

from verification import best_threshold_accuracy, verification_metrics


def test_best_threshold_perfectly_separable():
    cos = np.array([0.9, 0.9, 0.1, 0.1])
    labels = np.array([1, 1, 0, 0])
    acc, thr = best_threshold_accuracy(cos, labels)
    assert acc == 1.0
    assert 0.1 < thr <= 0.9


def test_metrics_no_folds_separable():
    cos = np.array([0.9, 0.8, 0.1, 0.2])
    labels = np.array([1, 1, 0, 0])
    m = verification_metrics(cos, labels)
    assert m["auc"] == 1.0
    assert m["accuracy"] == 1.0
    assert m["accuracy_std"] == 0.0
    assert m["tar_at_far_1e-3"] == pytest.approx(1.0)
    assert m["n_pairs"] == 4


def test_metrics_kfold_separable():
    cos = np.array([0.9, 0.9, 0.1, 0.1, 0.85, 0.95, 0.15, 0.05])
    labels = np.array([1, 1, 0, 0, 1, 1, 0, 0])
    folds = np.array([0, 0, 0, 0, 1, 1, 1, 1])
    m = verification_metrics(cos, labels, folds=folds)
    assert m["accuracy"] == 1.0
    assert m["accuracy_std"] == 0.0


def test_metrics_empty_and_single_class_are_vacuous():
    m = verification_metrics(np.array([]), np.array([]))
    assert np.isnan(m["auc"])
    assert m["accuracy"] == 0.0
    assert m["n_pairs"] == 0
    # single-class input must not raise, returns vacuous dict
    m2 = verification_metrics(np.array([0.9, 0.8]), np.array([1, 1]))
    assert m2["n_pairs"] == 2
    assert m2["accuracy"] == 0.0


def test_metrics_imperfect_auc():
    # overlapping scores -> AUC strictly between 0 and 1 (catches arg swaps)
    cos = np.array([0.9, 0.1, 0.8, 0.2])
    labels = np.array([1, 1, 0, 0])
    m = verification_metrics(cos, labels)
    assert m["auc"] == 0.5
    assert m["accuracy"] < 1.0
