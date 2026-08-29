import os
import numpy as np
import pytest
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import (
    Base, Source, Video, DetectionFrame, Face, Person, FaceCluster,
    PersonReference, ActionLog,
)
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.review import (
    create_person_from_reference, attach_reference, undo, ReviewError,
)


def _setup(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a" * 64); s.add(fr); s.flush()
    return v, fr


def _mk_cluster(s, v_id, fr_id, n, base_axis):
    """Unreviewed cluster of n faces, no person attached (pre-confirm state)."""
    c = FaceCluster(person_id=None, size=n, status="unreviewed", version=1)
    s.add(c); s.flush()
    e = np.zeros(512, dtype=np.float32); e[base_axis] = 1.0; e = l2_normalize(e)
    for i in range(n):
        s.add(Face(video_id=v_id, frame_id=fr_id, det_index=(base_axis * 100 + i),
                   bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9, crop_sha=f"{base_axis * 100 + i:064d}",
                   embedding=embedding_vector(e), quality_flags=0, aligned=True,
                   person_id=None, cluster_id=c.id))
    s.flush(); return c


def _mk_reference(s, status="ready", crop_sha="ref" + "0" * 61):
    ref = PersonReference(person_id=None, status=status, crop_sha=crop_sha,
                          image_sha="img" + "0" * 61)
    s.add(ref); s.flush(); return ref


def _engine(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


# ---------------------------------------------------------------- create flow

def test_create_from_reference_persists_person_locks_faces_sets_cover(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        c1 = _mk_cluster(s, v.id, fr.id, 3, 0)
        c2 = _mk_cluster(s, v.id, fr.id, 2, 1)
        ref = _mk_reference(s)
        s.commit()
        res = create_person_from_reference(
            s, name="Mom", reference_id=ref.id,
            cluster_ids=[c1.id, c2.id], versions=[c1.version, c2.version],
            set_cover=True)
        s.commit()
        assert "undo_token" in res and "person_id" in res
        person = s.get(Person, res["person_id"])
        assert person is not None and person.name == "Mom"
        # cover came from the reference crop
        assert person.cover_crop_sha == ref.crop_sha
        # reference attached to the new person
        assert s.get(PersonReference, ref.id).person_id == person.id
        # every face of both clusters is locked to the person
        faces = list(s.scalars(select(Face).where(Face.cluster_id.in_([c1.id, c2.id]))))
        assert len(faces) == 5
        assert all(f.person_id == person.id and f.locked for f in faces)
        # clusters named, versions bumped, pointed at person
        for cid, prev in [(c1.id, 1), (c2.id, 1)]:
            cc = s.get(FaceCluster, cid)
            assert cc.status == "named" and cc.version == prev + 1
            assert cc.person_id == person.id
        # exactly one action log row
        assert s.scalar(select(func.count()).select_from(ActionLog)) == 1


def test_create_from_reference_no_cover_when_set_cover_false(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        c1 = _mk_cluster(s, v.id, fr.id, 2, 0)
        ref = _mk_reference(s)
        s.commit()
        res = create_person_from_reference(
            s, name="Dad", reference_id=ref.id,
            cluster_ids=[c1.id], versions=[c1.version], set_cover=False)
        s.commit()
        person = s.get(Person, res["person_id"])
        assert person.cover_crop_sha is None
        assert s.get(PersonReference, ref.id).person_id == person.id


def test_create_from_reference_version_mismatch_raises(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        c1 = _mk_cluster(s, v.id, fr.id, 2, 0)
        ref = _mk_reference(s)
        s.commit()
        with pytest.raises(ReviewError, match="cluster_superseded"):
            create_person_from_reference(
                s, name="X", reference_id=ref.id,
                cluster_ids=[c1.id], versions=[c1.version + 9], set_cover=True)
        # nothing logged on a rejected op
        s.rollback()
        assert s.scalar(select(func.count()).select_from(ActionLog)) == 0


def test_create_from_reference_not_ready_raises(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        c1 = _mk_cluster(s, v.id, fr.id, 2, 0)
        ref = _mk_reference(s, status="pending")
        s.commit()
        with pytest.raises(ReviewError):
            create_person_from_reference(
                s, name="X", reference_id=ref.id,
                cluster_ids=[c1.id], versions=[c1.version], set_cover=True)


def test_create_from_reference_missing_reference_raises(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        c1 = _mk_cluster(s, v.id, fr.id, 2, 0)
        s.commit()
        with pytest.raises(ReviewError):
            create_person_from_reference(
                s, name="X", reference_id=99999,
                cluster_ids=[c1.id], versions=[c1.version], set_cover=True)


def test_create_from_reference_length_mismatch_raises(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        c1 = _mk_cluster(s, v.id, fr.id, 2, 0)
        ref = _mk_reference(s)
        s.commit()
        with pytest.raises(ReviewError):
            create_person_from_reference(
                s, name="X", reference_id=ref.id,
                cluster_ids=[c1.id], versions=[], set_cover=True)


def test_create_from_reference_blank_name_raises(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        c1 = _mk_cluster(s, v.id, fr.id, 2, 0)
        ref = _mk_reference(s)
        s.commit()
        with pytest.raises(ReviewError):
            create_person_from_reference(
                s, name="   ", reference_id=ref.id,
                cluster_ids=[c1.id], versions=[c1.version], set_cover=True)


def test_create_from_reference_oversize_list_raises(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        ref = _mk_reference(s)
        s.commit()
        ids = list(range(1, 502))
        with pytest.raises(ReviewError):
            create_person_from_reference(
                s, name="X", reference_id=ref.id,
                cluster_ids=ids, versions=[1] * len(ids), set_cover=True)


# ---------------------------------------------------------------- attach flow

def test_attach_reference_existing_person_sets_cover_and_locks(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        person = Person(name="Existing", cover_crop_sha="old" + "0" * 61)
        s.add(person); s.flush()
        c1 = _mk_cluster(s, v.id, fr.id, 2, 0)
        ref = _mk_reference(s)
        s.commit()
        res = attach_reference(
            s, person_id=person.id, reference_id=ref.id,
            cluster_ids=[c1.id], versions=[c1.version], set_cover=True)
        s.commit()
        assert "undo_token" in res and "person_id" not in res
        person = s.get(Person, person.id)
        assert person.cover_crop_sha == ref.crop_sha
        assert s.get(PersonReference, ref.id).person_id == person.id
        faces = list(s.scalars(select(Face).where(Face.cluster_id == c1.id)))
        assert all(f.person_id == person.id and f.locked for f in faces)
        cc = s.get(FaceCluster, c1.id)
        assert cc.status == "named" and cc.version == 2 and cc.person_id == person.id
        assert s.scalar(select(func.count()).select_from(ActionLog)) == 1


def test_attach_reference_empty_clusters_just_attach_and_cover(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        person = Person(name="Existing", cover_crop_sha=None)
        s.add(person); s.flush()
        ref = _mk_reference(s)
        s.commit()
        res = attach_reference(
            s, person_id=person.id, reference_id=ref.id,
            cluster_ids=[], versions=[], set_cover=True)
        s.commit()
        assert "undo_token" in res
        person = s.get(Person, person.id)
        assert person.cover_crop_sha == ref.crop_sha
        assert s.get(PersonReference, ref.id).person_id == person.id


def test_attach_reference_no_cover_keeps_prior(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        person = Person(name="Existing", cover_crop_sha="old" + "0" * 61)
        s.add(person); s.flush()
        ref = _mk_reference(s)
        s.commit()
        attach_reference(
            s, person_id=person.id, reference_id=ref.id,
            cluster_ids=[], versions=[], set_cover=False)
        s.commit()
        person = s.get(Person, person.id)
        assert person.cover_crop_sha == "old" + "0" * 61


def test_attach_reference_missing_person_raises(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        ref = _mk_reference(s)
        s.commit()
        with pytest.raises(ReviewError):
            attach_reference(s, person_id=99999, reference_id=ref.id,
                             cluster_ids=[], versions=[], set_cover=True)


def test_attach_reference_not_ready_raises(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        person = Person(name="P"); s.add(person); s.flush()
        ref = _mk_reference(s, status="failed")
        s.commit()
        with pytest.raises(ReviewError):
            attach_reference(s, person_id=person.id, reference_id=ref.id,
                             cluster_ids=[], versions=[], set_cover=True)


def test_attach_reference_version_mismatch_raises(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        person = Person(name="P"); s.add(person); s.flush()
        c1 = _mk_cluster(s, v.id, fr.id, 2, 0)
        ref = _mk_reference(s)
        s.commit()
        with pytest.raises(ReviewError, match="cluster_superseded"):
            attach_reference(s, person_id=person.id, reference_id=ref.id,
                             cluster_ids=[c1.id], versions=[c1.version + 5],
                             set_cover=True)


# ----------------------------------------------------------------------- undo

def test_undo_create_deletes_person_restores_faces_detaches_reference(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        c1 = _mk_cluster(s, v.id, fr.id, 3, 0)
        c2 = _mk_cluster(s, v.id, fr.id, 2, 1)
        ref = _mk_reference(s)
        s.commit()
        res = create_person_from_reference(
            s, name="Mom", reference_id=ref.id,
            cluster_ids=[c1.id, c2.id], versions=[c1.version, c2.version],
            set_cover=True)
        s.commit()
        person_id = res["person_id"]
        undo(s, res["undo_token"])
        s.commit()
        # person deleted
        assert s.get(Person, person_id) is None
        # faces restored: unlocked, no person, back in their original cluster
        faces = list(s.scalars(select(Face).where(Face.cluster_id.in_([c1.id, c2.id]))))
        assert len(faces) == 5
        assert all(f.person_id is None and not f.locked for f in faces)
        # clusters restored to unreviewed v1, no person
        for cid in (c1.id, c2.id):
            cc = s.get(FaceCluster, cid)
            assert cc.status == "unreviewed" and cc.version == 1 and cc.person_id is None
        # reference detached but still ready
        rref = s.get(PersonReference, ref.id)
        assert rref.person_id is None and rref.status == "ready"


def test_undo_attach_restores_cover_detaches_reference_keeps_person(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        old_cover = "old" + "0" * 61
        person = Person(name="Existing", cover_crop_sha=old_cover)
        s.add(person); s.flush()
        c1 = _mk_cluster(s, v.id, fr.id, 2, 0)
        ref = _mk_reference(s)
        s.commit()
        res = attach_reference(
            s, person_id=person.id, reference_id=ref.id,
            cluster_ids=[c1.id], versions=[c1.version], set_cover=True)
        s.commit()
        # sanity: cover was changed
        assert s.get(Person, person.id).cover_crop_sha == ref.crop_sha
        undo(s, res["undo_token"])
        s.commit()
        # person kept, cover restored to prior value
        kept = s.get(Person, person.id)
        assert kept is not None and kept.cover_crop_sha == old_cover
        # faces restored (unlocked, no person, original cluster)
        faces = list(s.scalars(select(Face).where(Face.cluster_id == c1.id)))
        assert all(f.person_id is None and not f.locked for f in faces)
        cc = s.get(FaceCluster, c1.id)
        assert cc.status == "unreviewed" and cc.version == 1 and cc.person_id is None
        # reference detached, still ready
        rref = s.get(PersonReference, ref.id)
        assert rref.person_id is None and rref.status == "ready"


def test_undo_attach_no_cover_change_leaves_cover(tmp_path):
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _setup(s)
        old_cover = "keep" + "0" * 60
        person = Person(name="Existing", cover_crop_sha=old_cover)
        s.add(person); s.flush()
        ref = _mk_reference(s)
        s.commit()
        res = attach_reference(
            s, person_id=person.id, reference_id=ref.id,
            cluster_ids=[], versions=[], set_cover=False)
        s.commit()
        undo(s, res["undo_token"])
        s.commit()
        assert s.get(Person, person.id).cover_crop_sha == old_cover
        assert s.get(PersonReference, ref.id).person_id is None
