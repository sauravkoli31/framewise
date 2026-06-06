import numpy as np
import cv2
from framewise.faces.model import get_model, Detection


def test_detects_a_face_and_embeds(face_image):
    img = cv2.imread(str(face_image("personA_1.jpg")))
    model = get_model()
    dets = model.detect(img)
    assert len(dets) >= 1
    d = dets[0]
    assert isinstance(d, Detection)
    assert d.bbox.shape == (4,) and d.landmarks.shape == (5, 2)
    assert 0.0 <= d.det_score <= 1.0
    # embed an aligned 112x112 BGR crop -> unit-norm 512-vec
    aligned = np.zeros((112, 112, 3), dtype=np.uint8)
    vec = model.embed(aligned)
    assert vec.shape == (512,) and vec.dtype == np.float32
    assert abs(np.linalg.norm(vec) - 1.0) < 1e-3


def test_embed_separates_identities(face_image):
    """Cross-task sanity: align+embed path must separate identities.
    Same-person cosine > 0.4, different-person cosine < 0.5 (and same > diff).
    Uses align_face from Task 4 once implemented."""
    from framewise.faces.align import align_face

    model = get_model()

    def _embed(name):
        img = cv2.imread(str(face_image(name)))
        dets = model.detect(img)
        assert dets, f"no face in {name}"
        aligned = align_face(img, dets[0].landmarks)
        return model.embed(aligned)

    a1 = _embed("personA_1.jpg")
    a2 = _embed("personA_2.jpg")
    b1 = _embed("personB_1.jpg")

    same = float(np.dot(a1, a2))
    diff = float(np.dot(a1, b1))
    assert same > 0.45, f"same-person cosine too low: {same}"
    assert diff < 0.5, f"diff-person cosine too high: {diff}"
    assert same > diff, f"same ({same}) not > diff ({diff})"
