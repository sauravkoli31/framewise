import json
import cv2
import numpy as np
from pathlib import Path
from framewise.faces.pipeline import process_frame, FaceResult

ROOT = Path(__file__).resolve().parents[2] / "fixtures" / "faces"


def _embed_first_face(name: str) -> np.ndarray:
    img = cv2.imread(str(ROOT / name))
    results = process_frame(img)
    assert results, f"no face found in {name}"
    return results[0].embedding


def test_process_frame_returns_aligned_embedded_faces(face_image):
    img = cv2.imread(str(face_image("personA_1.jpg")))
    results = process_frame(img)
    assert len(results) >= 1
    r = results[0]
    assert isinstance(r, FaceResult)
    assert r.embedding.shape == (512,)
    assert r.aligned.shape == (112, 112, 3)
    assert abs(np.linalg.norm(r.embedding) - 1.0) < 1e-3


def test_same_person_closer_than_different(face_image):
    a1 = _embed_first_face("personA_1.jpg")
    a2 = _embed_first_face("personA_2.jpg")
    b1 = _embed_first_face("personB_1.jpg")
    same = float(np.dot(a1, a2))         # cosine (unit vectors)
    diff = float(np.dot(a1, b1))
    assert same > diff
    assert same > 0.45                    # same-person ArcFace cosine floor


def test_detect_and_align_has_no_embedding(face_image):
    from framewise.faces.pipeline import detect_and_align, DetectedFace
    img = cv2.imread(str(face_image("personA_1.jpg")))
    faces = detect_and_align(img)
    assert faces and isinstance(faces[0], DetectedFace)
    assert faces[0].aligned.shape == (112, 112, 3)
    assert not hasattr(faces[0], "embedding")
    assert len(faces) == len(process_frame(img))


def test_process_frames_matches_per_frame(face_image):
    from framewise.faces.pipeline import process_frames
    img = cv2.imread(str(face_image("personA_1.jpg")))
    blank = np.zeros_like(img)
    batched = process_frames([img, blank, img])
    assert len(batched) == 3
    assert batched[1] == []                      # no faces in a blank frame
    single = process_frame(img)
    assert len(batched[0]) == len(single)
    assert np.allclose(batched[0][0].embedding, single[0].embedding, atol=1e-5)
    assert process_frames([]) == []
