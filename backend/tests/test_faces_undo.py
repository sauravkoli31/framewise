import os
import numpy as np
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster, FaceConstraint
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.review import name_cluster, eject_faces, undo, ReviewError


def _setup(tmp_path, n_faces=2):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        prov = Person(name="Person 1"); s.add(prov); s.flush()
        c = FaceCluster(person_id=prov.id, size=n_faces, status="unreviewed", version=1); s.add(c); s.flush()
        e = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
        face_ids = []
        for i in range(n_faces):
            f = Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                     crop_sha=f"{i:064d}", embedding=embedding_vector(e), quality_flags=0,
                     aligned=True, person_id=prov.id, cluster_id=c.id)
            s.add(f); s.flush(); face_ids.append(f.id)
        s.commit()
        return eng, Session, c.id, c.version, prov.id, face_ids


def test_undo_restores_prior_face_state(tmp_path):
    eng, Session, cid, cver, prov_id, _ = _setup(tmp_path, 2)
    with Session() as s:
        res = name_cluster(s, cid, cver, name="Mom"); s.commit()
        mom = s.scalar(select(Person).where(Person.name == "Mom"))
        assert all(f.person_id == mom.id and f.locked for f in s.scalars(select(Face)))
        undo(s, res["undo_token"]); s.commit()
        # faces restored to their pre-name state (back to the provisional person, unlocked)
        assert all(f.person_id == prov_id and not f.locked for f in s.scalars(select(Face)))


def test_undo_restores_cluster_version_and_status(tmp_path):
    """undo must restore the cluster's version and status to their pre-action values,
    not just face state. name_cluster bumps version 1->2 and sets status=named;
    after undo, version should be 1 and status should be unreviewed."""
    eng, Session, cid, cver, prov_id, _ = _setup(tmp_path, 2)
    with Session() as s:
        # record pre-action cluster state
        c = s.get(FaceCluster, cid)
        pre_version = c.version; pre_status = c.status  # 1, "unreviewed"
        res = name_cluster(s, cid, cver, name="Mom"); s.commit()
        # verify post-name state
        c = s.get(FaceCluster, cid)
        assert c.version == pre_version + 1
        assert c.status == "named"
        # undo
        undo(s, res["undo_token"]); s.commit()
        c = s.get(FaceCluster, cid)
        assert c.version == pre_version, f"expected version={pre_version}, got {c.version}"
        assert c.status == pre_status, f"expected status={pre_status!r}, got {c.status!r}"


def test_undo_unknown_token_errors(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        import pytest
        with pytest.raises(ReviewError):
            undo(s, "deadbeefdeadbeef")


def test_undo_already_undone_token_errors(tmp_path):
    """Attempting to undo the same token twice raises ReviewError."""
    eng, Session, cid, cver, prov_id, _ = _setup(tmp_path, 2)
    with Session() as s:
        import pytest
        res = name_cluster(s, cid, cver, name="Mom"); s.commit()
        undo(s, res["undo_token"]); s.commit()
        with pytest.raises(ReviewError):
            undo(s, res["undo_token"])


def test_undo_eject_removes_cannot_link_constraint(tmp_path):
    """Undoing an eject removes the CANNOT-link constraints that eject created."""
    from sqlalchemy import func
    eng, Session, cid, cver, prov_id, face_ids = _setup(tmp_path, 4)
    with Session() as s:
        res = eject_faces(s, cid, cver, [face_ids[0], face_ids[1]]); s.commit()
        # eject created CANNOT-link constraints
        count_before_undo = s.scalar(
            select(func.count()).select_from(FaceConstraint).where(FaceConstraint.type == "CANNOT"))
        assert count_before_undo >= 1
        undo(s, res["undo_token"]); s.commit()
        # constraints removed after undo
        count_after_undo = s.scalar(
            select(func.count()).select_from(FaceConstraint).where(FaceConstraint.type == "CANNOT"))
        assert count_after_undo == 0


def test_undo_name_deletes_orphaned_created_person(tmp_path):
    eng, Session, cid, cver, prov_id, _ = _setup(tmp_path, 2)
    with Session() as s:
        res = name_cluster(s, cid, cver, name="Mom"); s.commit()
        mom_id = s.scalar(select(Person.id).where(Person.name == "Mom"))
        undo(s, res["undo_token"]); s.commit()
        assert s.get(Person, mom_id) is None        # auto-created person removed
        assert s.get(Person, prov_id) is not None    # provisional person kept


def test_undo_not_a_person_restores_faces(tmp_path):
    from framewise.faces.review import mark_not_a_person
    eng, Session, cid, cver, prov_id, face_ids = _setup(tmp_path, 3)
    with Session() as s:
        res = mark_not_a_person(s, cid, cver); s.commit()
        assert all(s.get(Face, fid).ignored for fid in face_ids)
        undo(s, res["undo_token"]); s.commit()
        for fid in face_ids:
            f = s.get(Face, fid)
            assert not f.ignored and f.person_id == prov_id and f.cluster_id == cid
        assert s.get(FaceCluster, cid).status == "unreviewed"


def test_undo_bulk_assign_restores(tmp_path):
    from framewise.faces.review import bulk_assign
    eng, Session, cid, cver, prov_id, face_ids = _setup(tmp_path, 3)
    with Session() as s:
        target = Person(name="Target"); s.add(target); s.flush(); s.commit()
        res = bulk_assign(s, [cid], [cver], target.id); s.commit()
        assert all(s.get(Face, fid).person_id == target.id for fid in face_ids)
        undo(s, res["undo_token"]); s.commit()
        assert all(s.get(Face, fid).person_id == prov_id and not s.get(Face, fid).locked
                   for fid in face_ids)


def test_undo_merge_restores_both_clusters_and_deletes_created(tmp_path):
    from framewise.faces.review import merge_clusters
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        cl = {}
        for axis in (0, 1):
            p = Person(name=f"P{axis}"); s.add(p); s.flush()
            c = FaceCluster(person_id=p.id, size=2, status="unreviewed", version=1); s.add(c); s.flush()
            e = np.zeros(512, dtype=np.float32); e[axis] = 1.0; e = l2_normalize(e)
            for i in range(2):
                s.add(Face(video_id=v.id, frame_id=fr.id, det_index=axis*10+i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                           crop_sha=f"{axis*10+i:064d}", embedding=embedding_vector(e), quality_flags=0,
                           aligned=True, person_id=p.id, cluster_id=c.id))
            cl[axis] = (c.id, c.version, p.id)
        s.commit()
        res = merge_clusters(s, [cl[0][0], cl[1][0]], [cl[0][1], cl[1][1]], target_name="Rahul"); s.commit()
        rahul_id = s.scalar(select(Person.id).where(Person.name == "Rahul"))
        undo(s, res["undo_token"]); s.commit()
        assert s.get(Person, rahul_id) is None                       # created person deleted
        for axis in (0, 1):
            c_id, _, p_id = cl[axis]
            assert s.get(FaceCluster, c_id).version == 1 and s.get(FaceCluster, c_id).status == "unreviewed"
            assert all(f.person_id == p_id for f in s.scalars(select(Face).where(Face.cluster_id == c_id)))
