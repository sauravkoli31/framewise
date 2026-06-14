import os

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


_BUFFALO_L = os.path.expanduser("~/.insightface/models/buffalo_l")


@pytest.mark.skipif(not os.path.isdir(_BUFFALO_L), reason="buffalo_l model not cached")
def test_insightface_recognizer_embeds_unit_vector():
    r = build_recognizer("buffalo_l", "cpu", None)
    v = r.embed(np.random.randint(0, 255, (112, 112, 3), dtype=np.uint8))
    assert v.shape == (512,)
    assert r.dim == 512
    assert np.linalg.norm(v) == pytest.approx(1.0, abs=1e-3)
