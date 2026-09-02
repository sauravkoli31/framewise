import os
# backend/tests/test_faces_representatives.py
import numpy as np
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.medoids import person_representatives
import framewise.faces.medoids as medoids_module


def _axis(i):
    e = np.zeros(512, dtype=np.float32); e[i] = 1.0
    return l2_normalize(e)


def _seed(s, v, fr, axes):
    p = Person(name="P"); s.add(p); s.flush()
    for k, ax in enumerate(axes):
        s.add(Face(video_id=v, frame_id=fr, det_index=k, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha=f"{k:064d}", embedding=embedding_vector(_axis(ax)), quality_flags=0,
                   aligned=True, person_id=p.id))
    s.flush(); return p


def _env(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    s = Session().__enter__()
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
    return s, v, fr


def test_reps_cover_modes_and_capped(tmp_path):
    s, v, fr = _env(tmp_path)
    # 3 modes x 2 faces each -> 3 reps on the 3 axes
    p = _seed(s, v.id, fr.id, [0, 0, 1, 1, 2, 2]); s.commit()
    R = person_representatives(s, k=3)[p.id]
    assert R.shape == (3, 512)
    off = (R @ R.T)[~np.eye(3, dtype=bool)]
    assert float(off.max()) < 0.5            # the 3 reps are on the 3 distinct modes


def test_reps_returns_all_when_fewer_than_k(tmp_path):
    s, v, fr = _env(tmp_path)
    p = _seed(s, v.id, fr.id, [0, 1]); s.commit()
    assert person_representatives(s, k=3)[p.id].shape == (2, 512)


def test_reps_drop_low_support_noise_mode(tmp_path):
    s, v, fr = _env(tmp_path)
    # two strong modes (3 each) + a single noise face -> noise mode dropped (support<2)
    p = _seed(s, v.id, fr.id, [0, 0, 0, 1, 1, 1, 99]); s.commit()
    R = person_representatives(s, k=3, min_support=2)[p.id]
    # the lone axis-99 face must not become a representative
    assert all(float(np.max(r @ _axis(99))) < 0.99 for r in R)


def test_reps_deterministic(tmp_path):
    s, v, fr = _env(tmp_path)
    p = _seed(s, v.id, fr.id, [0, 0, 1, 2, 3]); s.commit()
    assert np.array_equal(person_representatives(s, k=3)[p.id],
                          person_representatives(s, k=3)[p.id])


def test_representative_input_is_bounded_per_person(monkeypatch, tmp_path):
    """A heavily tagged person must not load their entire embedding history."""
    s, v, fr = _env(tmp_path)
    p = _seed(s, v.id, fr.id, list(range(12))); s.commit()
    monkeypatch.setattr(medoids_module, "MAX_REPRESENTATIVE_FACE_INPUTS", 4,
                        raising=False)

    real_representatives = medoids_module.representatives

    def reject_unbounded_input(mat, k, min_support):
        assert len(mat) <= 4
        return real_representatives(mat, k, min_support)

    monkeypatch.setattr(medoids_module, "representatives", reject_unbounded_input)
    assert p.id in person_representatives(s, k=3)
