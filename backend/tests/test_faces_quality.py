import numpy as np
from framewise.faces.quality import quality_flags
from framewise.contracts.enums import QualityFlag


def _sharp_crop():
    rng = np.random.RandomState(0)
    return rng.randint(0, 255, (112, 112, 3), dtype=np.uint8)  # high-variance => sharp


def _blurry_crop():
    return np.full((112, 112, 3), 127, dtype=np.uint8)         # flat => blurry


def test_good_face_has_no_flags():
    bbox = np.array([0, 0, 120, 120], dtype=np.float32)
    lmk = np.array([[38, 51], [73, 51], [56, 71], [41, 92], [70, 92]], dtype=np.float32)
    assert quality_flags(0.9, bbox, _sharp_crop(), lmk) == QualityFlag.NONE


def test_low_det_small_and_blurry_flagged():
    small_bbox = np.array([0, 0, 30, 30], dtype=np.float32)
    lmk = np.array([[38, 51], [73, 51], [56, 71], [41, 92], [70, 92]], dtype=np.float32)
    f = quality_flags(0.4, small_bbox, _blurry_crop(), lmk)
    assert f & QualityFlag.LOW_DET
    assert f & QualityFlag.SMALL
    assert f & QualityFlag.BLURRY


def test_bad_pose_flagged_for_profile():
    # nose well off the eye midpoint relative to a short eye distance => high yaw
    bbox = np.array([0, 0, 120, 120], dtype=np.float32)
    profile_lmk = np.array([[40, 51], [75, 51], [105, 71], [45, 92], [80, 92]],
                           dtype=np.float32)  # nose_x=105 far from eye_mid=57.5
    f = quality_flags(0.9, bbox, _sharp_crop(), profile_lmk)
    assert f & QualityFlag.BAD_POSE
