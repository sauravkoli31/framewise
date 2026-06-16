import numpy as np
from framewise.faces.cluster import select_video_face_reps


def _unit(i, dim=512):
    v = np.zeros(dim, dtype=np.float32); v[i] = 1.0
    return v


def test_groups_distinct_faces_and_picks_highest_score_rep():
    # 3 detections of face A (indices 0,1,2) + 1 of face B (index 3).
    embs = [_unit(0), _unit(0), _unit(0), _unit(1)]
    scores = [0.7, 0.95, 0.8, 0.9]      # A's best is index 1
    flags = [0, 0, 0, 0]
    labels, reps = select_video_face_reps(embs, scores, flags)
    # two groups; A's three detections share one label, B its own
    assert labels[0] == labels[1] == labels[2]
    assert labels[3] != labels[0]
    assert len(reps) == 2
    assert reps[labels[0]] == 1          # highest det_score among A
    assert reps[labels[3]] == 3


def test_singleton_face_still_gets_a_group_and_rep():
    embs = [_unit(0)]
    labels, reps = select_video_face_reps(embs, [0.9], [0])
    assert len(set(labels)) == 1 and len(reps) == 1 and reps[labels[0]] == 0


def test_rep_prefers_quality_passing_then_falls_back():
    # One group (all face A). Highest score (idx 1) is low-quality; the rep must
    # be the best QUALITY-PASSING member (idx 2), not the highest-score one.
    embs = [_unit(0), _unit(0), _unit(0)]
    scores = [0.6, 0.99, 0.8]
    flags = [0, 4, 0]                    # idx 1 fails quality (flags != 0)
    labels, reps = select_video_face_reps(embs, scores, flags)
    assert reps[labels[0]] == 2
    # if NO member passes quality, fall back to highest score overall
    labels2, reps2 = select_video_face_reps(embs, scores, [4, 4, 4])
    assert reps2[labels2[0]] == 1


def test_empty():
    labels, reps = select_video_face_reps([], [], [])
    assert labels == [] and reps == {}
