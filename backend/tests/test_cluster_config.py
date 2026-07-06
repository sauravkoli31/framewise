# backend/tests/test_cluster_config.py
from framewise.faces import cluster_config as cfg


def test_threshold_invariants():
    assert cfg.MERGE_COS >= cfg.CLUSTER_COS          # never merge below the grouping bar
    # two-stage correctness: intra-video consolidation must be no stricter than
    # the cross-video grouping bar (else stage 1 fragments what stage 2 merges)
    assert cfg.INTRA_CLUSTER_COS <= cfg.CLUSTER_COS
    assert 1 <= cfg.REP_K <= 10
    assert cfg.REP_MIN_SUPPORT >= 1
    assert cfg.HDBSCAN_MIN_CLUSTER_SIZE >= 2
    assert 0.0 < cfg.ASSIGN_COS <= 1.0
    assert cfg.MERGE_WARN_P > 0


def test_suggest_thresholds_respect_invariant():
    # suggestion floor <= "likely" cutoff <= auto-assign line
    assert cfg.SUGGEST_COS <= cfg.SUGGEST_LIKELY_COS <= cfg.ASSIGN_COS
    assert cfg.SUGGEST_TOP_K >= 1
