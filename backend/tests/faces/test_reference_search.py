import numpy as np
from framewise.faces.reference_search import best_scores, fold_video_scores, rank_video_matches, VideoMatch
from framewise.faces.cluster_config import REF_FLOOR, REF_STRONG, REF_LIKELY

def _u(v): v = np.asarray(v, np.float32); return v/np.linalg.norm(v)

def test_best_scores_max_over_queries():
    q = np.stack([_u([1,0,0]), _u([0,1,0])])
    faces = np.stack([_u([1,0,0]), _u([0,0,1]), _u([1,1,0])])
    out = best_scores(q, faces)
    assert out.shape == (3,)
    assert out[0] == np.float32(1.0); assert out[1] < 0.01
    assert abs(out[2] - np.float32(0.70710677)) < 1e-5

def test_best_scores_empty():
    assert best_scores(np.stack([_u([1,0,0])]), np.zeros((0,3), np.float32)).shape == (0,)

def test_fold_video_scores_vectorized_max_and_count():
    vids = np.array([5,5,7], np.int64); scores = np.array([0.4,0.9,0.2], np.float32)
    f = fold_video_scores(vids, scores)
    assert abs(f[5][0]-0.9) < 1e-6 and f[5][1] == 2 and f[7][1] == 1

def test_rank_filters_sorts_truncates_and_tiers_boundaries():
    folded = {1:(np.float32(REF_STRONG+0.05),3), 2:(np.float32(REF_FLOOR-0.05),1), 3:(np.float32(REF_FLOOR+0.01),2)}
    out = rank_video_matches(folded, REF_FLOOR, 10)
    assert [m.video_id for m in out] == [1,3]
    assert out[0].tier == "strong" and isinstance(out[0], VideoMatch) and out[0].face_count == 3
    assert len(rank_video_matches(folded, REF_FLOOR, 1)) == 1
    # exact boundaries: == threshold is inclusive for the higher tier
    assert rank_video_matches({9:(np.float32(REF_STRONG),1)}, REF_FLOOR, 5)[0].tier == "strong"
    assert rank_video_matches({9:(np.float32(REF_LIKELY),1)}, REF_FLOOR, 5)[0].tier == "likely"
    assert rank_video_matches({9:(np.float32(REF_FLOOR),1)}, REF_FLOOR, 5)[0].tier == "possible"
