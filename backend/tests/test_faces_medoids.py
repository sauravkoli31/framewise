import os
import numpy as np
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.medoids import person_medoids, person_representatives


def _face(s, v, fr, idx, emb, person_id=None, flags=0):
    s.add(Face(video_id=v, frame_id=fr, det_index=idx, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
               crop_sha=f"{idx:064d}", embedding=embedding_vector(emb), quality_flags=flags,
               aligned=True, person_id=person_id)); s.flush()


def test_person_medoid_is_unit_and_near_its_members(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        base = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
        for i in range(3):
            jitter = base + 0.01 * np.random.RandomState(i).randn(512).astype(np.float32)
            _face(s, v.id, fr.id, i, l2_normalize(jitter), person_id=p.id)
        s.commit()
        med = person_medoids(s)
        assert p.id in med
        m = med[p.id]
        assert abs(np.linalg.norm(m) - 1.0) < 1e-3
        assert float(np.dot(m, base)) > 0.9   # medoid near the cluster center


def test_person_representatives_can_restrict_to_person_ids(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        pa = Person(name="A"); pb = Person(name="B"); s.add_all([pa, pb]); s.flush()
        base = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
        for i in range(3):
            _face(s, v.id, fr.id, i, base, person_id=pa.id)
        for i in range(3, 6):
            _face(s, v.id, fr.id, i, base, person_id=pb.id)
        s.commit()
        only_a = person_representatives(s, person_ids={pa.id})
        assert set(only_a.keys()) == {pa.id}
        both = person_representatives(s)
        assert set(both.keys()) == {pa.id, pb.id}
