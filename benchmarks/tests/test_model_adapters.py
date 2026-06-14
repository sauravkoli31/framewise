import numpy as np
import pytest

from model_adapters import adaface_preprocess, build_recognizer, DeviceUnavailable


def test_adaface_preprocess_shape_and_range():
    crop = np.full((112, 112, 3), 255, dtype=np.uint8)
    x = adaface_preprocess(crop)
    assert x.shape == (1, 3, 112, 112)
    assert x.dtype == np.float32
    # (255/255 - 0.5)/0.5 == 1.0 ; a zero pixel -> -1.0
    assert x.max() == pytest.approx(1.0)
    crop0 = np.zeros((112, 112, 3), dtype=np.uint8)
    assert adaface_preprocess(crop0).min() == pytest.approx(-1.0)


def test_build_recognizer_unknown_model():
    with pytest.raises(SystemExit):
        build_recognizer("not_a_model", "cpu", None)


def test_build_recognizer_adaface_requires_ckpt():
    with pytest.raises(SystemExit):
        build_recognizer("adaface_ir50", "cpu", None)
