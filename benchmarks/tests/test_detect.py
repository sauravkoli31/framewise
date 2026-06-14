import numpy as np

from detect import best_face


def test_best_face_picks_highest_score():
    a = (np.zeros((112, 112, 3), np.uint8), 0.4, np.zeros(4))
    b = (np.ones((112, 112, 3), np.uint8), 0.9, np.zeros(4))
    chosen = best_face([a, b])
    assert chosen is b


def test_best_face_empty_is_none():
    assert best_face([]) is None
