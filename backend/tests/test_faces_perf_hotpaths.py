import os
"""Characterization + equivalence guards for the three face-clustering hot-path
perf refactors (GitHub #5 greedy_threshold_labels, #10 recluster assembly loop,
#27 assign_online per-person max).

These are PERF-ONLY changes: output must be byte-for-byte identical. Each guard
either (a) pins a golden captured from the original implementation, or (b)
compares the optimized code against a naive reference embedded here (a verbatim
copy of the pre-refactor logic), over randomized inputs including exact ties.
"""
from collections import defaultdict

import numpy as np
from sqlalchemy import select

from framewise.contracts.embeddings import l2_normalize, embedding_vector
from framewise.db.models import (Base, DetectionFrame, Face, FaceCluster, Person,
                                 Source, Video)
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.cluster import assign_online, recluster
from framewise.faces.core import greedy_threshold_labels, two_stage_labels


# ---------------------------------------------------------------------------
# #5 greedy_threshold_labels — naive reference == verbatim pre-refactor loop
# ---------------------------------------------------------------------------

def _naive_greedy_threshold_labels(mat, threshold, min_cluster_size):
    """Verbatim copy of the ORIGINAL greedy_threshold_labels (norm recomputed
    every comparison). The optimized version must match this exactly."""
    members: list[list[int]] = []
    sums: list[np.ndarray] = []
    for i in range(len(mat)):
        vec = mat[i]
        best, best_sim = -1, threshold
        for g in range(len(sums)):
            centroid = sums[g]
            sim = float(vec @ centroid) / (float(np.linalg.norm(centroid)) or 1.0)
            if sim >= best_sim:
                best, best_sim = g, sim
        if best == -1:
            sums.append(vec.copy())
            members.append([i])
        else:
            sums[best] = sums[best] + vec
            members[best].append(i)
    labels = [-1] * len(mat)
    nxt = 0
    for g, mem in enumerate(members):
        if len(mem) >= min_cluster_size:
            for idx in mem:
                labels[idx] = nxt
            nxt += 1
    return labels


def test_greedy_matches_naive_over_random_inputs():
    """Optimized greedy == frozen naive reference across many random matrices,
    thresholds and min sizes (this is the numeric-equivalence proof)."""
    rng = np.random.default_rng(0)
    for trial in range(60):
        n = int(rng.integers(1, 40))
        dim = int(rng.integers(2, 24))
        mat = rng.normal(size=(n, dim)).astype(np.float32)
        mat /= np.linalg.norm(mat, axis=1, keepdims=True)
        threshold = float(rng.uniform(0.1, 0.9))
        mcs = int(rng.integers(1, 4))
        assert (greedy_threshold_labels(mat, threshold, mcs)
                == _naive_greedy_threshold_labels(mat, threshold, mcs)), trial


def test_greedy_ties_prefer_later_group_like_original():
    """Exact-tie tie-break: `>=` makes a later (higher-index) group win. Duplicate
    identical rows exercise this; optimized must match the frozen reference."""
    v0 = l2_normalize(np.array([1, 0, 0, 0], dtype=np.float32))
    v1 = l2_normalize(np.array([0, 1, 0, 0], dtype=np.float32))
    # rows: seed a, seed b, then a row identical to both seeds' running centroids
    mat = np.stack([v0, v1, v0.copy(), v1.copy(), v0.copy()])
    assert (greedy_threshold_labels(mat, 0.9, 1)
            == _naive_greedy_threshold_labels(mat, 0.9, 1))


def test_greedy_golden_g1():
    """Golden captured from the original on a fixed 40x16 random fixture."""
    rng = np.random.default_rng(12345)
    mat = rng.normal(size=(40, 16)).astype(np.float32)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True)
    assert greedy_threshold_labels(mat, threshold=0.35, min_cluster_size=2) == [
        0, 1, 0, 2, 3, 4, 0, 5, 3, 6, 4, 1, 5, 0, 0, 5, 7, 7, 8, 8, -1, 0, 1, 9,
        3, 6, 2, -1, -1, 2, -1, 5, 7, 0, -1, 7, 9, 0, 6, -1]


def test_greedy_golden_g2_inclusive_threshold():
    e0, e1, e2 = np.eye(3, 8, dtype=np.float32)
    mat = np.stack([
        l2_normalize(e0 + 0.05 * e2), l2_normalize(e0 - 0.05 * e2),
        l2_normalize(e1 + 0.05 * e2), l2_normalize(e1 - 0.05 * e2), e2])
    assert greedy_threshold_labels(mat, threshold=0.6, min_cluster_size=2) == [0, 0, 1, 1, -1]


def test_two_stage_golden_g3():
    """two_stage_labels golden — exercises greedy on both intra and cross passes."""
    rng = np.random.default_rng(999)
    mat = rng.normal(size=(30, 12)).astype(np.float32)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True)
    vids = [i % 4 for i in range(30)]
    assert two_stage_labels(mat, vids, intra_threshold=0.30, cross_threshold=0.35,
                            min_cluster_size=2) == [
        -1, 0, 5, 1, -1, 0, 4, 2, 0, 4, 4, 2, 1, 1, -1, 0, 2, 2, 4, 2, 0, 2, -1,
        2, 0, 1, 5, 0, 3, 3]


# ---------------------------------------------------------------------------
# #10 recluster assembly — single-pass grouping == double comprehension
# ---------------------------------------------------------------------------

def test_recluster_grouping_single_pass_matches_double_comprehension():
    """The refactor replaces two O(N) comprehensions per label with one O(N)
    pass. Prove the per-label member-id list and row-index list (and their order)
    are identical for arbitrary label/id vectors."""
    rng = np.random.default_rng(4)
    for _ in range(50):
        n = int(rng.integers(1, 60))
        labels = [int(x) for x in rng.integers(-1, 6, size=n)]
        ids = [1000 + i for i in range(n)]  # face ids in row order
        # old: two comprehensions per distinct label
        old = {}
        for label in sorted(set(labels) - {-1}):
            members = [i for i, lb in zip(ids, labels) if int(lb) == label]
            rows = [k for k, lb in enumerate(labels) if int(lb) == label]
            old[label] = (members, rows)
        # new: single pass label -> row indices
        label_rows: dict[int, list[int]] = defaultdict(list)
        for k, lb in enumerate(labels):
            ilb = int(lb)
            if ilb != -1:
                label_rows[ilb].append(k)
        new = {}
        for label in sorted(label_rows):
            rows = label_rows[label]
            members = [ids[k] for k in rows]
            new[label] = (members, rows)
        assert new == old


def _recluster_fixture(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        rng = np.random.RandomState(7)
        idx = 0
        for vi in range(2):
            v = Video(source_id=src.id, abs_path=f"/v{vi}", content_hash=f"h{vi}",
                      filename=f"v{vi}"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha=f"{vi:064d}")
            s.add(fr); s.flush()
            for ident in range(2):
                base = np.zeros(512, dtype=np.float32); base[ident] = 1.0
                for _ in range(5):
                    e = l2_normalize((base + 0.02 * rng.randn(512)).astype(np.float32))
                    s.add(Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox=[0.0, 0.0, 1.0, 1.0],
                               det_score=0.9, crop_sha=f"{idx:064d}",
                               embedding=embedding_vector(e), quality_flags=0, aligned=True))
                    idx += 1
        s.commit()
    return Session


def test_recluster_golden_membership(tmp_path):
    """Full recluster golden: person names, cluster sizes, medoids, covers and
    exact per-cluster member face ids must match the pre-refactor capture."""
    import json
    Session = _recluster_fixture(tmp_path)
    with Session() as s:
        res = recluster(s, min_cluster_size=3); s.commit()
        assert res == {"clustered": 20, "noise": 0}
        clusters = list(s.scalars(select(FaceCluster).order_by(FaceCluster.id)))
        got = []
        for c in clusters:
            members = sorted(f.id for f in s.scalars(select(Face).where(Face.cluster_id == c.id)))
            p = s.get(Person, c.person_id)
            got.append({"name": p.name, "size": c.size, "medoid": json.loads(c.medoid_face_ids),
                        "cover": p.cover_face_id, "members": members})
        assert got == [
            {"name": "Person 1", "size": 10, "medoid": [1], "cover": 1,
             "members": [1, 2, 3, 4, 5, 11, 12, 13, 14, 15]},
            {"name": "Person 2", "size": 10, "medoid": [17], "cover": 17,
             "members": [6, 7, 8, 9, 10, 16, 17, 18, 19, 20]}]


# ---------------------------------------------------------------------------
# #27 assign_online per-person max — reduceat == masked-max loop
# ---------------------------------------------------------------------------

def _naive_best_person(sims, owner, n_persons, threshold):
    """Verbatim copy of the ORIGINAL per-person max decision loop."""
    best_i, best_sim = -1, threshold
    for i in range(n_persons):
        ps = float(sims[owner == i].max())
        if ps >= best_sim:
            best_i, best_sim = i, ps
    return best_i


def _reduceat_best_person(sims, starts, threshold):
    """The optimized selection: per-person segment max via reduceat, last-max
    tie-break (mirrors `>=`), gated at threshold."""
    seg_max = np.maximum.reduceat(sims, starts)
    best_i = len(seg_max) - 1 - int(np.argmax(seg_max[::-1]))
    return best_i if float(seg_max[best_i]) >= threshold else -1


def test_assign_per_person_max_reduceat_matches_masked_loop():
    rng = np.random.default_rng(11)
    for _ in range(200):
        n_persons = int(rng.integers(1, 8))
        counts = rng.integers(1, 5, size=n_persons)          # each person >= 1 rep
        owner = np.concatenate([np.full(c, i) for i, c in enumerate(counts)])
        starts = np.concatenate(([0], np.cumsum(counts)[:-1]))
        total = int(counts.sum())
        # mix continuous and quantized sims so exact ties across persons occur
        if rng.random() < 0.5:
            sims = rng.normal(size=total).astype(np.float32)
        else:
            sims = rng.integers(-2, 3, size=total).astype(np.float32) / 2.0
        threshold = float(rng.uniform(-1.0, 1.0))
        assert (_reduceat_best_person(sims, starts, threshold)
                == _naive_best_person(sims, owner, n_persons, threshold))


def _assign_fixture(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a" * 64); s.add(fr); s.flush()
        rng = np.random.RandomState(3)
        for axis in range(3):
            p = Person(name=f"P{axis}"); s.add(p); s.flush()
            base = np.zeros(512, dtype=np.float32); base[axis] = 1.0
            c = FaceCluster(person_id=p.id, size=3, status="unreviewed",
                            centroid=embedding_vector(l2_normalize(base)), version=1)
            s.add(c); s.flush()
            for i in range(3):
                e = l2_normalize((base + 0.03 * rng.randn(512)).astype(np.float32))
                s.add(Face(video_id=v.id, frame_id=fr.id, det_index=axis * 10 + i, bbox=[0.0, 0.0, 1.0, 1.0],
                           det_score=0.9, crop_sha=f"e{axis}{i:062d}", embedding=embedding_vector(e),
                           quality_flags=0, aligned=True, person_id=p.id, cluster_id=c.id))
        s.flush()
        newfaces = []
        for j, (axis, jit) in enumerate([(0, 0.05), (1, 0.05), (2, 0.05), (7, 0.0)]):
            base = np.zeros(512, dtype=np.float32); base[axis] = 1.0
            e = l2_normalize((base + jit * rng.randn(512)).astype(np.float32))
            f = Face(video_id=v.id, frame_id=fr.id, det_index=500 + j, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                     crop_sha=f"n{j:063d}", embedding=embedding_vector(e), quality_flags=0, aligned=True)
            s.add(f); s.flush(); newfaces.append(f.id)
        s.commit()
        return Session, v.id, newfaces


def test_assign_online_golden(tmp_path):
    """assign_online golden: exactly the 3 near faces attach to their person +
    cluster; the far face stays unassigned (pre-refactor capture)."""
    Session, vid, newfaces = _assign_fixture(tmp_path)
    with Session() as s:
        n = assign_online(s, vid); s.commit()
        assert n == 3
        got = []
        for fid in newfaces:
            f = s.get(Face, fid)
            pname = s.get(Person, f.person_id).name if f.person_id else None
            got.append((fid, pname, f.cluster_id is not None))
        assert got == [(10, "P0", True), (11, "P1", True), (12, "P2", True), (13, None, False)]
