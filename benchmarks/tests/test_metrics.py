from metrics import evaluate


def test_perfect_clustering():
    m = evaluate([0, 0, 1, 1], [5, 5, 7, 7])
    assert m["precision"] == m["recall"] == m["f1"] == 1.0
    assert m["ari"] == 1.0
    assert m["noise_rate"] == 0.0
    assert m["n_clusters"] == 2


def test_false_merge_costs_precision():
    m = evaluate([0, 0, 1, 1], [0, 0, 0, 0])
    # 6 predicted same-cluster pairs, only 2 truly same -> precision 1/3
    assert abs(m["precision"] - 2 / 6) < 1e-9
    assert m["recall"] == 1.0


def test_noise_costs_recall_not_precision():
    m = evaluate([0, 0, 0], [0, 0, -1])
    assert m["precision"] == 1.0
    assert abs(m["recall"] - 1 / 3) < 1e-9
    assert abs(m["noise_rate"] - 1 / 3) < 1e-9
    assert m["n_clusters"] == 1


def test_all_noise():
    m = evaluate([0, 0], [-1, -1])
    assert m["recall"] == 0.0 and m["precision"] == 1.0
    assert m["noise_rate"] == 1.0 and m["n_clusters"] == 0


def test_empty_input_is_vacuously_perfect():
    m = evaluate([], [])
    assert m["precision"] == m["recall"] == m["f1"] == 1.0
    assert m["noise_rate"] == 0.0 and m["n_clusters"] == 0
