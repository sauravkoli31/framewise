import os
import json
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster, ActionLog
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.review import mark_not_a_person, bulk_assign


def _cluster(s, v, fr, axis, n=3):
    p = Person(name=f"P{axis}"); s.add(p); s.flush()
    c = FaceCluster(person_id=p.id, size=n, status="unreviewed", version=1); s.add(c); s.flush()
    e = np.zeros(512, dtype=np.float32); e[axis]=1.0; e=l2_normalize(e)
    for i in range(n):
        s.add(Face(video_id=v, frame_id=fr, det_index=axis*100+i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha=f"{axis*100+i:064d}", embedding=embedding_vector(e), quality_flags=0,
                   aligned=True, person_id=p.id, cluster_id=c.id))
    s.flush(); return c


def _ctx(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        vid, frid = v.id, fr.id
        s.commit()
    return eng, Session, vid, frid


def test_not_a_person_marks_faces_ignored(tmp_path):
    eng, Session, vid, frid = _ctx(tmp_path)
    with Session() as s:
        c = _cluster(s, vid, frid, 0)
        # capture face ids BEFORE the op (it sets cluster_id=None, so a
        # post-op query by cluster_id would return [] and vacuously pass)
        face_ids = [f.id for f in s.scalars(select(Face).where(Face.cluster_id == c.id))]
        s.commit()
        mark_not_a_person(s, c.id, c.version); s.commit()
        faces = [s.get(Face, fid) for fid in face_ids]
        assert faces and all(f.ignored and f.person_id is None and f.cluster_id is None
                             for f in faces)
        assert s.get(FaceCluster, c.id).status == "ignored"


def test_not_a_person_snapshots_cluster_state(tmp_path):
    """cluster snapshot captured before status/version mutated."""
    eng, Session, vid, frid = _ctx(tmp_path)
    with Session() as s:
        c = _cluster(s, vid, frid, 0); s.commit()
        pre_version = c.version; pre_status = c.status
        mark_not_a_person(s, c.id, c.version); s.commit()
        log = s.scalar(select(ActionLog))
        snap = json.loads(log.snapshot)
        assert snap["clusters"][0]["version"] == pre_version
        assert snap["clusters"][0]["status"] == pre_status


def test_bulk_assign_assigns_many_clusters_to_one_person(tmp_path):
    eng, Session, vid, frid = _ctx(tmp_path)
    with Session() as s:
        c1 = _cluster(s, vid, frid, 0); c2 = _cluster(s, vid, frid, 1)
        person = Person(name="Target"); s.add(person); s.flush()
        s.commit()
        bulk_assign(s, [c1.id, c2.id], [c1.version, c2.version], person.id); s.commit()
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id == person.id)) == 6


def test_bulk_assign_snapshots_all_cluster_states(tmp_path):
    """bulk_assign snapshot captures all affected clusters before mutation."""
    eng, Session, vid, frid = _ctx(tmp_path)
    with Session() as s:
        c1 = _cluster(s, vid, frid, 0); c2 = _cluster(s, vid, frid, 1)
        person = Person(name="Target"); s.add(person); s.flush()
        s.commit()
        pre1_ver = c1.version; pre2_ver = c2.version
        bulk_assign(s, [c1.id, c2.id], [c1.version, c2.version], person.id); s.commit()
        log = s.scalar(select(ActionLog))
        snap = json.loads(log.snapshot)
        cluster_snap_versions = {cs["id"]: cs["version"] for cs in snap["clusters"]}
        assert cluster_snap_versions[c1.id] == pre1_ver
        assert cluster_snap_versions[c2.id] == pre2_ver
