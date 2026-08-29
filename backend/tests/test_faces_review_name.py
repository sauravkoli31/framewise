import os
import numpy as np
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster, ActionLog
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.review import name_cluster, ReviewError


def _cluster_of(s, n=3):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
    p = Person(name="Person 1"); s.add(p); s.flush()
    c = FaceCluster(person_id=p.id, size=n, status="unreviewed", version=1); s.add(c); s.flush()
    base = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
    for i in range(n):
        s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha=f"{i:064d}", embedding=embedding_vector(base), quality_flags=0,
                   aligned=True, person_id=p.id, cluster_id=c.id))
    s.flush(); return c, p


def test_name_new_person_locks_faces_and_logs(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        c, _prov = _cluster_of(s, 3); s.commit()
        res = name_cluster(s, c.id, c.version, name="Mom")
        s.commit()
        person = s.scalar(select(Person).where(Person.name == "Mom"))
        assert person is not None
        faces = list(s.scalars(select(Face).where(Face.cluster_id == c.id)))
        assert all(f.person_id == person.id and f.locked for f in faces)
        assert s.get(FaceCluster, c.id).status == "named"
        assert s.scalar(select(ActionLog)) is not None       # undo snapshot recorded
        assert "undo_token" in res


def test_name_stale_version_conflicts(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        c, _ = _cluster_of(s, 3); s.commit()
        import pytest
        with pytest.raises(ReviewError, match="cluster_superseded"):
            name_cluster(s, c.id, c.version + 99, name="X")    # stale version
