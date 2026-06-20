"""Tests for framewise.faces.reference_match — medoid-max cluster ranking."""
import numpy as np
import pytest

from framewise.contracts.embeddings import l2_normalize


# ---------------------------------------------------------------------------
# Helpers to build synthetic unit vectors
# ---------------------------------------------------------------------------

def _unit(v) -> np.ndarray:
    return l2_normalize(np.array(v, dtype=np.float32))


def _make_cand(cluster_id, version, medoid_vecs, size=10, hero_sha=None,
               sample_crops=None, video_count=1):
    """Build a ClusterCand with the given medoid matrix."""
    from framewise.faces.reference_match import ClusterCand
    return ClusterCand(
        cluster_id=cluster_id,
        version=version,
        size=size,
        hero_sha=hero_sha,
        sample_crops=sample_crops or [],
        video_count=video_count,
        medoid_vecs=medoid_vecs,
    )


# ---------------------------------------------------------------------------
# ClusterMatch dataclass
# ---------------------------------------------------------------------------

class TestClusterMatchDataclass:
    def test_fields_accessible(self):
        from framewise.faces.reference_match import ClusterMatch
        m = ClusterMatch(
            cluster_id=1, version=2, score=0.5, tier="strong",
            size=10, hero_sha="abc", sample_crops=["sha1"], video_count=3,
        )
        assert m.cluster_id == 1
        assert m.version == 2
        assert m.score == 0.5
        assert m.tier == "strong"
        assert m.size == 10
        assert m.hero_sha == "abc"
        assert m.sample_crops == ["sha1"]
        assert m.video_count == 3


# ---------------------------------------------------------------------------
# rank_clusters_for_reference
# ---------------------------------------------------------------------------

class TestRankClusters:
    """Build 3 candidates at known dot-products to ref_vec, verify ordering."""

    def setup_method(self):
        from framewise.faces.reference_match import rank_clusters_for_reference

        self.rank = rank_clusters_for_reference

        # Build an orthonormal basis in 512-d using the first 3 standard basis vecs
        e1 = _unit([1] + [0] * 511)   # basis vector 1
        e2 = _unit([0, 1] + [0] * 510)  # basis vector 2
        e3 = _unit([0, 0, 1] + [0] * 509)  # basis vector 3

        # ref_vec aligned with e1
        self.ref_vec = e1.copy()

        # Candidate A: single medoid = e1 → score 1.0 (strong)
        self.cand_a = _make_cand(1, 1, e1.reshape(1, 512), size=5)

        # Candidate B: single medoid = mix of e1 and e2, normalized → ~0.4-ish
        mix = _unit([0.5, 0.866, 0] + [0] * 509)
        # dot with e1 = 0.5
        self.cand_b_score = float(mix @ self.ref_vec)  # should be 0.5
        self.cand_b = _make_cand(2, 3, mix.reshape(1, 512), size=8)

        # Candidate C: orthogonal to e1, score = 0.0 (below floor)
        self.cand_c = _make_cand(3, 1, e2.reshape(1, 512), size=2)

    def test_empty_input_returns_empty(self):
        result = self.rank(self.ref_vec, [], top_k=10)
        assert result == []

    def test_ordering_descending(self):
        result = self.rank(self.ref_vec, [self.cand_b, self.cand_a], top_k=10)
        scores = [r.score for r in result]
        assert scores == sorted(scores, reverse=True)
        assert result[0].cluster_id == 1   # cand_a has score 1.0

    def test_sub_floor_dropped(self):
        """Candidate with score below REF_FLOOR (0.32) must be excluded."""
        result = self.rank(self.ref_vec, [self.cand_a, self.cand_c], top_k=10)
        ids = [r.cluster_id for r in result]
        assert 3 not in ids   # cand_c is sub-floor

    def test_top_k_truncation(self):
        result = self.rank(self.ref_vec, [self.cand_a, self.cand_b], top_k=1)
        assert len(result) == 1
        assert result[0].cluster_id == 1

    def test_tier_assigned_correctly(self):
        result = self.rank(self.ref_vec, [self.cand_a], top_k=10)
        assert result[0].tier == "strong"   # score ≈ 1.0 >= 0.45

    def test_tier_likely(self):
        """Candidate with score ~0.40 should be 'likely'."""
        # construct a vec that dots to 0.40 with e1
        # v = 0.40*e1 + sqrt(1-0.16)*e2 => normalized by construction
        val = 0.40
        rest = (1 - val**2) ** 0.5
        v = _unit([val, rest] + [0] * 510)
        score = float(v @ self.ref_vec)   # ≈ 0.40
        cand = _make_cand(10, 1, v.reshape(1, 512))
        result = self.rank(self.ref_vec, [cand], top_k=10)
        assert result[0].tier == "likely"

    def test_tier_possible(self):
        """Candidate with score ~0.33 should be 'possible'."""
        val = 0.33
        rest = (1 - val**2) ** 0.5
        v = _unit([val, rest] + [0] * 510)
        cand = _make_cand(11, 1, v.reshape(1, 512))
        result = self.rank(self.ref_vec, [cand], top_k=10)
        assert result[0].tier == "possible"

    def test_medoid_max_picks_best_medoid(self):
        """Multi-medoid candidate: score = max over all medoid sims."""
        e1 = _unit([1] + [0] * 511)
        e2 = _unit([0, 1] + [0] * 510)
        # medoid 0: score = 0 (orthogonal), medoid 1: score = 1.0
        medoids = np.stack([e2, e1])   # shape (2, 512)
        cand = _make_cand(20, 1, medoids)
        result = self.rank(e1, [cand], top_k=10)
        assert len(result) == 1
        assert abs(result[0].score - 1.0) < 1e-5

    def test_fields_propagated_to_match(self):
        """ClusterMatch carries cluster_id, version, size, hero_sha, sample_crops, video_count."""
        cand = _make_cand(
            cluster_id=99, version=7, medoid_vecs=self.ref_vec.reshape(1, 512),
            size=42, hero_sha="hero123", sample_crops=["c1", "c2"], video_count=5,
        )
        result = self.rank(self.ref_vec, [cand], top_k=10)
        assert len(result) == 1
        m = result[0]
        assert m.cluster_id == 99
        assert m.version == 7
        assert m.size == 42
        assert m.hero_sha == "hero123"
        assert m.sample_crops == ["c1", "c2"]
        assert m.video_count == 5
