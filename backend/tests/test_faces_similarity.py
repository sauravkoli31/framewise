import os
import numpy as np
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Video, Source, DetectionFrame, Face
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.similarity import load_face_matrix


def _seed(session, n, dim=512):
    src = Source(label="s", root_path="/x"); session.add(src); session.flush()
    v = Video(source_id=src.id, abs_path="/x/a.mp4", content_hash="h", filename="a.mp4"); session.add(v); session.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1.0, image_sha="a"*64); session.add(fr); session.flush()
    rng = np.random.RandomState(0)
    for i in range(n):
        emb = l2_normalize(rng.randn(dim).astype(np.float32))
        session.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0],
                         det_score=0.9, crop_sha=f"{i:064d}", embedding=embedding_vector(emb),
                         quality_flags=0, aligned=True))
    session.flush()
    return v.id


def test_load_face_matrix_returns_ids_and_unit_rows(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        _seed(s, 5); s.commit()
        ids, mat = load_face_matrix(s, Face.person_id.is_(None))
        assert len(ids) == 5 and mat.shape == (5, 512) and mat.dtype == np.float32
        norms = np.linalg.norm(mat, axis=1)
        assert np.allclose(norms, 1.0, atol=1e-3)


def test_load_face_matrix_empty(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        ids, mat = load_face_matrix(s, Face.person_id.is_(None))
        assert ids == [] and mat.shape == (0, 512)
