import numpy as np
from framewise.faces.align import align_face, ARCFACE_DST


def test_align_outputs_112_and_is_deterministic():
    img = np.full((300, 300, 3), 127, dtype=np.uint8)
    # synthetic landmarks roughly matching a centered face
    lmk = np.array([[110, 130], [190, 130], [150, 170],
                    [120, 210], [180, 210]], dtype=np.float32)
    a = align_face(img, lmk)
    assert a.shape == (112, 112, 3) and a.dtype == np.uint8
    b = align_face(img, lmk)
    assert np.array_equal(a, b)            # deterministic


def test_dst_template_is_5x2():
    assert ARCFACE_DST.shape == (5, 2)
