# backend/tests/test_faces_core.py
"""Direct tests for the pure clustering core (framewise.faces.core).

These run with NO database — that's the point of the module. The final test
guards the purity invariant so DB coupling can't creep back in."""
import inspect
import subprocess
import sys

import numpy as np
import pytest

from framewise.contracts.embeddings import l2_normalize
from framewise.faces.core import (complete_linkage_groups, enforce_cannot_link,
                                   greedy_threshold_labels, rank_person_matches,
                                   representatives)


def test_greedy_groups_by_cosine_threshold():
    e0, e1, e2 = np.eye(3, 8, dtype=np.float32)
    mat = np.stack([
        l2_normalize(e0 + 0.05 * e2),
        l2_normalize(e0 - 0.05 * e2),
        l2_normalize(e1 + 0.05 * e2),
        l2_normalize(e1 - 0.05 * e2),
        e2,  # lone face: seeds a group of 1 -> below min_cluster_size -> noise
    ])
    labels = greedy_threshold_labels(mat, threshold=0.6, min_cluster_size=2)
    assert labels[0] == labels[1]
    assert labels[2] == labels[3]
    assert labels[0] != labels[2]
    assert labels[4] == -1
    # kept groups are renumbered contiguously from 0 in seed order
    assert set(labels[:4]) == {0, 1}


def test_greedy_empty_input():
    assert greedy_threshold_labels(np.zeros((0, 8), dtype=np.float32),
                                   threshold=0.5, min_cluster_size=2) == []


def test_greedy_threshold_is_inclusive():
    v = np.zeros(8, dtype=np.float32)
    v[0] = 1.0
    mat = np.stack([v, v.copy()])   # identical rows: cosine exactly 1.0
    assert greedy_threshold_labels(mat, threshold=1.0, min_cluster_size=2) == [0, 0]


def test_cannot_link_splits_second_face_to_fresh_label():
    labels = [0, 0, 1, -1]
    out = enforce_cannot_link(labels, [(0, 1)])
    assert out == [0, 2, 1, -1]          # b moved to a brand-new label
    assert labels == [0, 0, 1, -1]       # input not mutated


def test_cannot_link_ignores_noise_and_cross_group_pairs():
    labels = [0, 1, -1, -1]
    assert enforce_cannot_link(labels, [(0, 1), (2, 3)]) == labels


def test_cannot_link_all_noise_input():
    assert enforce_cannot_link([-1, -1], [(0, 1)]) == [-1, -1]


def test_cannot_link_chained_pairs_get_distinct_fresh_labels():
    assert enforce_cannot_link([0, 0, 0], [(0, 1), (0, 2)]) == [0, 1, 2]


def test_representatives_passthrough_when_n_leq_k():
    mat = np.eye(2, 8, dtype=np.float32)
    R = representatives(mat, k=3, min_support=2)
    assert np.array_equal(R, mat)
    assert R is not mat   # returns a copy, not the input


def test_representatives_are_real_rows_of_input():
    rng = np.random.default_rng(0)
    base = np.zeros(8, dtype=np.float32)
    base[0] = 1.0
    mat = np.stack([l2_normalize(base + 0.1 * rng.normal(size=8).astype(np.float32))
                    for _ in range(10)])
    R = representatives(mat, k=3, min_support=2)
    assert 1 <= len(R) <= 3
    for r in R:
        assert any(np.array_equal(r, row) for row in mat)  # medoids, not synthetic centroids


def test_representatives_deterministic():
    rng = np.random.default_rng(1)
    mat = rng.normal(size=(12, 8)).astype(np.float32)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True)
    assert np.array_equal(representatives(mat, k=3, min_support=2),
                          representatives(mat, k=3, min_support=2))


def test_representatives_duplicate_rows_collapse_to_single_medoid():
    row = np.zeros(8, dtype=np.float32)
    row[0] = 1.0
    mat = np.stack([row] * 5)             # k_eff < 2 path: all rows identical
    R = representatives(mat, k=3, min_support=2)
    assert R.shape == (1, 8)
    assert np.array_equal(R[0], row)


def test_representatives_all_modes_below_support_fall_back_to_one_medoid():
    rng = np.random.default_rng(2)
    mat = rng.normal(size=(8, 8)).astype(np.float32)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True)
    R = representatives(mat, k=3, min_support=99)   # every mode under support
    assert R.shape == (1, 8)
    assert any(np.array_equal(R[0], r) for r in mat)


def _sim_matrix(n, pairs):
    S = np.zeros((n, n), dtype=np.float32)
    for i, j, v in pairs:
        S[i, j] = S[j, i] = v
    return S


def test_complete_linkage_requires_full_clique():
    # 0-1 and 1-2 similar but 0-2 not: single-linkage would chain all three;
    # complete-linkage must merge only the best pair.
    S = _sim_matrix(3, [(0, 1, 0.9), (1, 2, 0.9), (0, 2, 0.1)])
    assert complete_linkage_groups(S, threshold=0.5) == [[0, 1]]


def test_complete_linkage_merges_full_clique():
    S = _sim_matrix(3, [(0, 1, 0.9), (1, 2, 0.8), (0, 2, 0.7)])
    assert complete_linkage_groups(S, threshold=0.5) == [[0, 1, 2]]


def test_two_confirmed_never_merge():
    S = _sim_matrix(2, [(0, 1, 0.9)])
    assert complete_linkage_groups(S, threshold=0.5,
                                   confirmed=frozenset({0, 1})) == []


def test_blocked_pair_never_merges():
    S = _sim_matrix(2, [(0, 1, 0.9)])
    assert complete_linkage_groups(S, threshold=0.5,
                                   blocked={frozenset((0, 1))}) == []


def test_one_confirmed_plus_unconfirmed_can_merge():
    S = _sim_matrix(2, [(0, 1, 0.9)])
    assert complete_linkage_groups(S, threshold=0.5,
                                   confirmed=frozenset({0})) == [[0, 1]]


def test_disjoint_groups_ordered_by_smallest_member():
    S = _sim_matrix(5, [(1, 2, 0.9), (3, 4, 0.8)])   # two pairs, 0 alone
    assert complete_linkage_groups(S, threshold=0.5) == [[1, 2], [3, 4]]


def test_blocked_pair_vetoes_transitive_group_union():
    # 0-1 and 1-2 both above threshold and clique-complete via 0-2,
    # but 0-2 is blocked: the union {0,1,2} must not form.
    S = _sim_matrix(3, [(0, 1, 0.9), (1, 2, 0.8), (0, 2, 0.7)])
    groups = complete_linkage_groups(S, threshold=0.5,
                                     blocked={frozenset((0, 2))})
    assert groups == [[0, 1]]   # best pair merges; 2 can't join across the block


def test_rank_person_matches_orders_by_score_desc_and_floors():
    centroid = np.array([1.0, 0.0], dtype=np.float32)
    rep_mat = np.array([[1.0, 0.0],            # person 0: cosine 1.0
                        [0.5, 0.8660254]],     # person 1: cosine 0.5
                       dtype=np.float32)
    owner = np.array([0, 1])
    out = rank_person_matches(centroid, rep_mat, owner, n_persons=2, top_k=3, floor=0.4)
    assert [i for i, _ in out] == [0, 1]
    assert out[0][1] == pytest.approx(1.0)
    # floor above person 1's score drops it
    out2 = rank_person_matches(centroid, rep_mat, owner, n_persons=2, top_k=3, floor=0.6)
    assert [i for i, _ in out2] == [0]


def test_rank_person_matches_takes_max_over_a_persons_reps():
    centroid = np.array([1.0, 0.0], dtype=np.float32)
    rep_mat = np.array([[0.0, 1.0], [1.0, 0.0]], dtype=np.float32)  # both reps -> person 0
    owner = np.array([0, 0])
    out = rank_person_matches(centroid, rep_mat, owner, n_persons=1, top_k=3, floor=0.0)
    assert out[0][0] == 0 and out[0][1] == pytest.approx(1.0)


def test_rank_person_matches_caps_top_k_and_handles_empty():
    centroid = np.array([1.0, 0.0], dtype=np.float32)
    rep_mat = np.array([[1.0, 0.0], [0.9, 0.4358899]], dtype=np.float32)
    owner = np.array([0, 1])
    assert len(rank_person_matches(centroid, rep_mat, owner, 2, top_k=1, floor=0.0)) == 1
    empty = rank_person_matches(np.zeros(2, dtype=np.float32),
                                np.zeros((0, 2), dtype=np.float32),
                                np.array([], dtype=int), n_persons=0, top_k=3, floor=0.3)
    assert empty == []


def test_core_module_stays_pure():
    import framewise.faces.core as core
    src = inspect.getsource(core)
    assert "sqlalchemy" not in src
    assert "framewise.db" not in src
    # transitive/aliased imports: a fresh interpreter importing core must not
    # load the DB layer (in-process sys.modules is polluted by other tests)
    out = subprocess.run(
        [sys.executable, "-c",
         "import sys, framewise.faces.core; "
         "print(sorted(m for m in sys.modules if m.startswith(('sqlalchemy', 'framewise.db'))))"],
        capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
