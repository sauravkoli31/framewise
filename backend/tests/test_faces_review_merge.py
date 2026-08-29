import os
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.review import merge_clusters


def _mk_cluster(s, v, fr, name, n, base_axis):
    p = Person(name=name); s.add(p); s.flush()
    c = FaceCluster(person_id=p.id, size=n, status="unreviewed", version=1); s.add(c); s.flush()
    e = np.zeros(512, dtype=np.float32); e[base_axis] = 1.0; e = l2_normalize(e)
    for i in range(n):
        s.add(Face(video_id=v, frame_id=fr, det_index=(base_axis*100+i), bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha=f"{base_axis*100+i:064d}", embedding=embedding_vector(e), quality_flags=0,
                   aligned=True, person_id=p.id, cluster_id=c.id))
    s.flush(); return c, p


def test_merge_unions_faces_into_one_person(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        c1, p1 = _mk_cluster(s, v.id, fr.id, "P1", 3, 0)
        c2, p2 = _mk_cluster(s, v.id, fr.id, "P2", 2, 1)
        s.commit()
        res = merge_clusters(s, [c1.id, c2.id], [c1.version, c2.version], target_name="Rahul")
        s.commit()
        rahul = s.scalar(select(Person).where(Person.name == "Rahul"))
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id == rahul.id)) == 5
        assert all(f.locked for f in s.scalars(select(Face).where(Face.person_id == rahul.id)))
        assert "undo_token" in res


def test_merge_stale_version_conflicts(tmp_path):
    import pytest
    from framewise.faces.review import ReviewError
    from framewise.db.models import ActionLog
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        c1, _ = _mk_cluster(s, v.id, fr.id, "P1", 3, 0)
        c2, _ = _mk_cluster(s, v.id, fr.id, "P2", 2, 1)
        s.commit()
        with pytest.raises(ReviewError, match="cluster_superseded"):
            merge_clusters(s, [c1.id, c2.id], [c1.version + 5, c2.version], target_name="X")
        # nothing logged on a rejected merge
        assert s.scalar(select(func.count()).select_from(ActionLog)) == 0


def test_merge_logs_action_bumps_versions_and_status(tmp_path):
    from framewise.db.models import ActionLog, FaceCluster
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        c1, _ = _mk_cluster(s, v.id, fr.id, "P1", 3, 0)
        c2, _ = _mk_cluster(s, v.id, fr.id, "P2", 2, 1)
        s.commit()
        res = merge_clusters(s, [c1.id, c2.id], [c1.version, c2.version], target_name="R"); s.commit()
        assert s.scalar(select(func.count()).select_from(ActionLog)) == 1
        assert s.get(FaceCluster, c1.id).status == "named" and s.get(FaceCluster, c1.id).version == 2
        assert res["cluster_versions"][c1.id] == 2
