import os
import numpy as np
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.cluster import assign_online


def _setup(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def _add_face(s, v, fr, idx, emb, person_id=None, flags=0):
    f = Face(video_id=v, frame_id=fr, det_index=idx, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
             crop_sha=f"{idx:064d}", embedding=embedding_vector(emb), quality_flags=flags,
             aligned=True, person_id=person_id)
    s.add(f); s.flush(); return f


def test_assign_online_matches_existing_person(tmp_path):
    eng, Session = _setup(tmp_path)
    base = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
    far = l2_normalize(np.array([0.0, 1.0]+[0.0]*510, dtype=np.float32))
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        _add_face(s, v.id, fr.id, 0, base, person_id=p.id)        # existing member
        new_close = _add_face(s, v.id, fr.id, 1, l2_normalize(base + 0.02*np.random.RandomState(1).randn(512).astype(np.float32)))
        new_far = _add_face(s, v.id, fr.id, 2, far)               # unrelated
        s.commit()
        n = assign_online(s, v.id)
        s.commit()
        assert s.get(Face, new_close.id).person_id == p.id        # matched
        assert s.get(Face, new_far.id).person_id is None          # below threshold -> unassigned
        assert n == 1
