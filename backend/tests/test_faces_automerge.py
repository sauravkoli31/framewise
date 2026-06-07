# backend/tests/test_faces_automerge.py
import json
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import (Base, Source, Video, DetectionFrame, Face, Person,
                                 FaceCluster, FaceConstraint, ActionLog)
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.merge import auto_merge_persons
from framewise.faces.review import undo


def _v(axis):
    e = np.zeros(512, dtype=np.float32); e[axis] = 1.0
    return l2_normalize(e)


def _vec(axis, jitter=0.0, seed=0):
    e = np.zeros(512, dtype=np.float32); e[axis] = 1.0
    if jitter:
        e = e + jitter * np.random.RandomState(seed).randn(512).astype(np.float32)
    return l2_normalize(e)


def _setup(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
    v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2); s.flush()
    fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a"*64); s.add(fr1)
    fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b"*64); s.add(fr2); s.flush()
    return v1, v2, fr1, fr2


def _person(s, v, fr, axis, n, status="unreviewed", base_det=0, jitter=0.0):
    p = Person(name=f"P{axis}"); s.add(p); s.flush()
    c = FaceCluster(person_id=p.id, size=n, status=status, version=1); s.add(c); s.flush()
    faces = []
    for i in range(n):
        f = Face(video_id=v, frame_id=fr, det_index=base_det + i, bbox="[]", det_score=0.9,
                 crop_sha=f"{axis}{base_det+i:063d}", embedding=pack_embedding(_vec(axis, jitter, i)),
                 quality_flags=0, aligned=True, person_id=p.id, cluster_id=c.id)
        s.add(f); faces.append(f)
    s.flush(); return p, c, faces


def _new(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_merges_two_provisional_same_identity(tmp_path):
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        _person(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        _person(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        s.commit()
        res = auto_merge_persons(s); s.commit()
        assert res["persons_removed"] == 1
        assert len({f.person_id for f in s.scalars(select(Face))}) == 1


def test_does_not_merge_two_distinct_identities(tmp_path):
    """NEGATIVE: two different people (axes 0 and 30, cosine 0) must NOT merge."""
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        _person(s, v1.id, fr1.id, axis=0, n=3, base_det=0)
        _person(s, v2.id, fr2.id, axis=30, n=3, base_det=100)
        s.commit()
        res = auto_merge_persons(s); s.commit()
        assert res["persons_removed"] == 0
        assert s.scalar(select(func.count()).select_from(Person)) == 2


def test_clique_required_no_chaining(tmp_path):
    """A-B similar and B-C similar but A-C dissimilar must NOT all collapse:
    complete-linkage forbids chaining. With MERGE_COS=0.6, set cos(A,B)=cos(B,C)=0.7,
    cos(A,C)=0.0 -> B merges with at most one of A/C, never all three."""
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        # Build three persons whose single reps realize the desired pairwise cosines.
        # A on axis 0; C on axis 1 (cos A,C = 0); B = unit(0.7*A + x*C-ish) chosen so
        # cos(B,A)=cos(B,C)=0.7. Use B = l2norm(a*e0 + a*e1) with a=1 -> cos to each = 1/sqrt2 ~0.707.
        import numpy as np
        for gi, (axis_vec, name) in enumerate(
                [(_v(0), "A"), (_v(1), "C"), (l2_normalize(_v(0)+_v(1)), "B")]):
            p = Person(name=name); s.add(p); s.flush()
            c = FaceCluster(person_id=p.id, size=2, status="unreviewed", version=1); s.add(c); s.flush()
            for i in range(2):
                s.add(Face(video_id=v1.id, frame_id=fr1.id, det_index=gi*10 + i,
                           bbox="[]", det_score=0.9, crop_sha=f"{name}{i:063d}",
                           embedding=pack_embedding(axis_vec), quality_flags=0, aligned=True,
                           person_id=p.id, cluster_id=c.id))
        s.commit()
        res = auto_merge_persons(s, merge_threshold=0.6); s.commit()
        # cos(A,C)=0 < 0.6, so A and C can never be in one clique. At most one pair merges.
        assert s.scalar(select(func.count()).select_from(Person)) >= 2


def test_does_not_merge_two_named(tmp_path):
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        _person(s, v1.id, fr1.id, axis=0, n=2, status="named", base_det=0)
        _person(s, v2.id, fr2.id, axis=0, n=2, status="named", base_det=100)
        s.commit()
        res = auto_merge_persons(s); s.commit()
        assert res["persons_removed"] == 0
        assert s.scalar(select(func.count()).select_from(Person)) == 2


def test_provisional_merges_into_named_without_locking(tmp_path):
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        named_p, _, _ = _person(s, v1.id, fr1.id, axis=0, n=2, status="named", base_det=0)
        prov_p, _, _ = _person(s, v2.id, fr2.id, axis=0, n=2, status="unreviewed", base_det=100)
        s.commit()
        auto_merge_persons(s); s.commit()
        assert {f.person_id for f in s.scalars(select(Face))} == {named_p.id}
        assert all(f.locked is False for f in s.scalars(select(Face)))   # soft merge
        assert s.get(Person, prov_p.id) is None


def test_respects_cannot_link(tmp_path):
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        p1, _, f1 = _person(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        p2, _, f2 = _person(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        s.add(FaceConstraint(face_a=f1[0].id, face_b=f2[0].id, type="CANNOT")); s.commit()
        res = auto_merge_persons(s); s.commit()
        assert res["persons_removed"] == 0


def test_auto_merge_is_undoable(tmp_path):
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        p1, _, _ = _person(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        p2, _, _ = _person(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        s.commit()
        auto_merge_persons(s); s.commit()
        tok = json.loads(s.scalar(select(ActionLog.snapshot).where(ActionLog.kind == "auto_merge")))["token"]
        undo(s, tok); s.commit()
        assert s.scalar(select(func.count()).select_from(Person)) == 2
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id == p1.id)) == 2
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id == p2.id)) == 2


def test_idempotent_second_run_is_noop(tmp_path):
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        _person(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        _person(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        s.commit()
        auto_merge_persons(s); s.commit()
        assert auto_merge_persons(s)["persons_removed"] == 0
