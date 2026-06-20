"""Tests for framewise.faces.reference — pure helpers, no ML deps."""
import numpy as np
import pytest

from framewise.faces.pipeline import FaceResult
from framewise.contracts.enums import QualityFlag


# ---------------------------------------------------------------------------
# Helpers to build minimal FaceResult fixtures
# ---------------------------------------------------------------------------

def _make_face(
    bbox,            # [x1, y1, x2, y2]
    det_score=0.9,
    flags=QualityFlag.NONE,
) -> FaceResult:
    """Construct a FaceResult with minimal dummy arrays."""
    return FaceResult(
        bbox=np.array(bbox, dtype=np.float32),
        det_score=det_score,
        landmarks=np.zeros((5, 2), dtype=np.float32),
        aligned=np.zeros((112, 112, 3), dtype=np.uint8),
        embedding=np.zeros(512, dtype=np.float32),
        flags=flags,
    )


def _bbox_area(bbox):
    x1, y1, x2, y2 = bbox
    return (x2 - x1) * (y2 - y1)


# ---------------------------------------------------------------------------
# sniff_image_kind tests
# ---------------------------------------------------------------------------

class TestSniffImageKind:
    def test_jpeg_magic(self):
        from framewise.faces.reference import sniff_image_kind
        head = bytes([0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10])
        assert sniff_image_kind(head) == "jpeg"

    def test_png_magic(self):
        from framewise.faces.reference import sniff_image_kind
        head = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        assert sniff_image_kind(head) == "png"

    def test_garbage_returns_none(self):
        from framewise.faces.reference import sniff_image_kind
        assert sniff_image_kind(b"\x00\x01\x02\x03") is None

    def test_empty_returns_none(self):
        from framewise.faces.reference import sniff_image_kind
        assert sniff_image_kind(b"") is None

    def test_short_jpeg_prefix(self):
        """Only 2 bytes — not enough to match JPEG (need 3)."""
        from framewise.faces.reference import sniff_image_kind
        assert sniff_image_kind(bytes([0xFF, 0xD8])) is None

    def test_short_png_prefix(self):
        """7 bytes — not enough to match PNG (need 8)."""
        from framewise.faces.reference import sniff_image_kind
        assert sniff_image_kind(bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A])) is None


# ---------------------------------------------------------------------------
# pick_best_face tests
# ---------------------------------------------------------------------------

class TestPickBestFace:
    def test_empty_returns_none(self):
        from framewise.faces.reference import pick_best_face
        assert pick_best_face([]) is None

    def test_single_flagged_face_returned(self):
        """All-flagged list must still return the single face."""
        from framewise.faces.reference import pick_best_face
        face = _make_face([0, 0, 10, 10], flags=QualityFlag.BLURRY)
        result = pick_best_face([face])
        assert result is face

    def test_two_passing_faces_picks_larger_bbox(self):
        from framewise.faces.reference import pick_best_face
        small = _make_face([0, 0, 10, 10])   # area = 100
        large = _make_face([0, 0, 20, 20])   # area = 400
        result = pick_best_face([small, large])
        assert result is large

    def test_passing_beats_flagged_even_if_smaller(self):
        """Quality-passing face wins over larger flagged face."""
        from framewise.faces.reference import pick_best_face
        big_bad = _make_face([0, 0, 50, 50], flags=QualityFlag.SMALL)  # area=2500, bad
        small_good = _make_face([0, 0, 20, 20], flags=QualityFlag.NONE)  # area=400, good
        result = pick_best_face([big_bad, small_good])
        assert result is small_good

    def test_all_flagged_returns_largest(self):
        """When every face is flagged, pick the biggest by area."""
        from framewise.faces.reference import pick_best_face
        f1 = _make_face([0, 0, 10, 10], flags=QualityFlag.LOW_DET)  # 100
        f2 = _make_face([0, 0, 30, 30], flags=QualityFlag.BLURRY)   # 900
        f3 = _make_face([0, 0, 20, 20], flags=QualityFlag.SMALL)    # 400
        result = pick_best_face([f1, f2, f3])
        assert result is f2

    def test_tie_break_by_det_score(self):
        """Same area, quality-passing: higher det_score wins."""
        from framewise.faces.reference import pick_best_face
        f1 = _make_face([0, 0, 10, 10], det_score=0.7)  # area=100
        f2 = _make_face([0, 0, 10, 10], det_score=0.95)  # area=100, higher score
        result = pick_best_face([f1, f2])
        assert result is f2

    def test_mix_quality_tiebreak_within_good_pool(self):
        """Among quality-passing faces, tie-break by det_score."""
        from framewise.faces.reference import pick_best_face
        good_low = _make_face([0, 0, 10, 10], det_score=0.6)
        good_high = _make_face([0, 0, 10, 10], det_score=0.9)
        bad_large = _make_face([0, 0, 50, 50], flags=QualityFlag.BAD_POSE, det_score=1.0)
        result = pick_best_face([good_low, good_high, bad_large])
        assert result is good_high


# ---------------------------------------------------------------------------
# tier_for_score tests
# ---------------------------------------------------------------------------

class TestTierForScore:
    def setup_method(self):
        from framewise.faces.reference import tier_for_score
        self.tier = tier_for_score

    def test_above_ref_strong(self):
        assert self.tier(0.50) == "strong"

    def test_exactly_ref_strong(self):
        assert self.tier(0.45) == "strong"

    def test_between_likely_and_strong(self):
        assert self.tier(0.40) == "likely"

    def test_exactly_ref_likely(self):
        assert self.tier(0.38) == "likely"

    def test_between_floor_and_likely(self):
        assert self.tier(0.33) == "possible"

    def test_exactly_ref_floor(self):
        assert self.tier(0.32) == "possible"

    def test_below_ref_floor(self):
        assert self.tier(0.31) is None


# ---------------------------------------------------------------------------
# Constants tests
# ---------------------------------------------------------------------------

class TestConstants:
    def test_image_caps_exist(self):
        from framewise.faces import reference
        assert reference.MAX_REFERENCE_BYTES == 15 * 1024 * 1024
        assert reference.MAX_REFERENCE_PIXELS == 50_000_000
        assert reference.MAX_REFERENCE_SIDE == 8192

    def test_ref_thresholds_in_cluster_config(self):
        from framewise.faces import cluster_config as cfg
        assert cfg.REF_STRONG == 0.45
        assert cfg.REF_LIKELY == 0.38
        assert cfg.REF_FLOOR == 0.32

    def test_ref_thresholds_ordering(self):
        from framewise.faces import cluster_config as cfg
        assert cfg.REF_FLOOR < cfg.REF_LIKELY <= cfg.REF_STRONG
