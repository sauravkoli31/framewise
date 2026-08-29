import os
# backend/tests/test_faces_automerge.py
import json
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import (Base, Source, Video, DetectionFrame, Face, Person,
                                 FaceCluster, FaceConstraint, PersonReference, ActionLog)
from framewise.contracts.embeddings import embedding_vector, l2_normalize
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
        f = Face(video_id=v, frame_id=fr, det_index=base_det + i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                 crop_sha=f"{axis}{base_det+i:063d}", embedding=embedding_vector(_vec(axis, jitter, i)),
                 quality_flags=0, aligned=True, person_id=p.id, cluster_id=c.id)
        s.add(f); faces.append(f)
    s.flush(); return p, c, faces


def _new(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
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
                           bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9, crop_sha=f"{name}{i:063d}",
                           embedding=embedding_vector(axis_vec), quality_flags=0, aligned=True,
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


def test_merge_loser_holding_reference_does_not_crash(tmp_path):
    """Regression (issue #3): the LOSING person may own a PersonReference row while
    having zero confirmed clusters (attach_reference allows cluster_ids=[]). Under
    PostgreSQL foreign-key enforcement the person delete would raise an FK IntegrityError and
    roll back the whole recluster txn — deterministically failing every future
    RECLUSTER job. The merge must complete and re-home the reference onto the
    survivor (the merged identity)."""
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        survivor, _, _ = _person(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        loser, _, _ = _person(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        # loser has a reference but NO confirmed clusters -> eligible as merge loser
        ref = PersonReference(person_id=loser.id, status="ready", crop_sha="c" * 64)
        s.add(ref); s.commit()
        ref_id, survivor_id, loser_id = ref.id, survivor.id, loser.id

        # must NOT raise IntegrityError; loser (higher id, unconfirmed) is removed
        res = auto_merge_persons(s); s.commit()
        assert res["persons_removed"] == 1
        assert s.get(Person, loser_id) is None
        # the reference now belongs to the surviving merged identity, not a
        # dangling/deleted person id
        assert s.get(PersonReference, ref_id).person_id == survivor_id


def test_merge_with_reference_round_trips_undo(tmp_path):
    """Undo of an auto_merge that moved a reference must restore both the removed
    person AND the reference's prior owner (no dangling FK)."""
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        survivor, _, _ = _person(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        loser, _, _ = _person(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        ref = PersonReference(person_id=loser.id, status="ready", crop_sha="d" * 64)
        s.add(ref); s.commit()
        ref_id, loser_id = ref.id, loser.id

        auto_merge_persons(s); s.commit()
        tok = json.loads(s.scalar(
            select(ActionLog.snapshot).where(ActionLog.kind == "auto_merge")))["token"]
        undo(s, tok); s.commit()

        assert s.get(Person, loser_id) is not None
        assert s.get(PersonReference, ref_id).person_id == loser_id


def test_merge_loser_multiple_refs_move_and_survivor_ref_untouched(tmp_path):
    """Edge (issue #3): a loser may own SEVERAL references of mixed status; all of
    them must re-home to the survivor, while the survivor's OWN reference is left
    untouched (re-homing is scoped to the gone persons, not a blanket rewrite)."""
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        survivor, _, _ = _person(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        loser, _, _ = _person(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        surv_ref = PersonReference(person_id=survivor.id, status="ready", crop_sha="s" * 64)
        loser_refs = [
            PersonReference(person_id=loser.id, status="ready", crop_sha="a" * 64),
            PersonReference(person_id=loser.id, status="pending", crop_sha="b" * 64),
            PersonReference(person_id=loser.id, status="failed", crop_sha="e" * 64),
        ]
        s.add_all([surv_ref, *loser_refs]); s.commit()
        surv_ref_id = surv_ref.id
        loser_ref_ids = [r.id for r in loser_refs]
        survivor_id, loser_id = survivor.id, loser.id

        assert auto_merge_persons(s)["persons_removed"] == 1
        s.commit()
        assert s.get(Person, loser_id) is None
        # every reference the loser owned (regardless of status) now points at survivor
        for rid in loser_ref_ids:
            assert s.get(PersonReference, rid).person_id == survivor_id
        # the survivor's own reference is unchanged
        assert s.get(PersonReference, surv_ref_id).person_id == survivor_id


def test_merge_group_multiple_losers_refs_round_trip_undo(tmp_path):
    """Edge (issue #3): a merge collapsing THREE same-identity persons re-homes each
    loser's reference onto the single survivor, and undo restores every reference to
    its OWN original owner (not just the last-processed one)."""
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        v3 = Video(source_id=v1.source_id, abs_path="/c", content_hash="h3", filename="c")
        s.add(v3); s.flush()
        fr3 = DetectionFrame(video_id=v3.id, ts_seconds=1, image_sha="c" * 64)
        s.add(fr3); s.flush()
        survivor, _, _ = _person(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        loser1, _, _ = _person(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        loser2, _, _ = _person(s, v3.id, fr3.id, axis=0, n=2, base_det=200)
        r1 = PersonReference(person_id=loser1.id, status="ready", crop_sha="1" * 64)
        r2 = PersonReference(person_id=loser2.id, status="ready", crop_sha="2" * 64)
        s.add_all([r1, r2]); s.commit()
        survivor_id = survivor.id
        pairs = [(r1.id, loser1.id), (r2.id, loser2.id)]

        assert auto_merge_persons(s)["persons_removed"] == 2
        s.commit()
        for rid, _orig in pairs:
            assert s.get(PersonReference, rid).person_id == survivor_id

        tok = json.loads(s.scalar(
            select(ActionLog.snapshot).where(ActionLog.kind == "auto_merge")))["token"]
        undo(s, tok); s.commit()
        # each reference restored to ITS own original owner
        for rid, orig_owner in pairs:
            assert s.get(PersonReference, rid).person_id == orig_owner
