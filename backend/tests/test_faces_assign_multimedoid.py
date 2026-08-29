import os
# backend/tests/test_faces_assign_multimedoid.py
import numpy as np
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.cluster import assign_online


def _axis(i):
    e = np.zeros(512, dtype=np.float32); e[i] = 1.0
    return l2_normalize(e)


def test_assign_matches_a_minority_mode(tmp_path):
    """A person with THREE appearance modes (axes 0,1,2). A new face on axis 2
    has cosine ~1.0 to the axis-2 representative but only ~0.577 to the single
    MEAN of the three modes. With ASSIGN_COS just above the mean-cosine, the OLD
    single-mean code would NOT assign; the rep-based code MUST."""
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
        v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2); s.flush()
        fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a"*64); s.add(fr1)
        fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b"*64); s.add(fr2); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        for k, ax in enumerate([0, 0, 1, 1, 2, 2]):       # trimodal: mean-cos to any axis = 1/sqrt(3) ~ 0.577
            s.add(Face(video_id=v1.id, frame_id=fr1.id, det_index=k, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                       crop_sha=f"{k:064d}", embedding=embedding_vector(_axis(ax)), quality_flags=0,
                       aligned=True, person_id=p.id))
        s.add(Face(video_id=v2.id, frame_id=fr2.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha="z"*64, embedding=embedding_vector(_axis(2)), quality_flags=0,
                   aligned=True, person_id=None))
        s.commit()
        # threshold 0.6 > mean-cosine 0.577, < rep-cosine 1.0  => only rep-based assigns
        n = assign_online(s, v2.id, threshold=0.6)
        s.commit()
        assert n == 1
        assert s.scalar(select(Face).where(Face.video_id == v2.id)).person_id == p.id
