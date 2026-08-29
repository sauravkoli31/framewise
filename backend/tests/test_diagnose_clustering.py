import os
# backend/tests/test_diagnose_clustering.py
import numpy as np
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.diagnostics import analyze


def _axis(i):
    e = np.zeros(512, dtype=np.float32); e[i] = 1.0
    return l2_normalize(e)


def _face(s, v, fr, idx, vec, pid):
    s.add(Face(video_id=v, frame_id=fr, det_index=idx, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
               crop_sha=f"{idx:064d}", embedding=embedding_vector(vec), quality_flags=0,
               aligned=True, person_id=pid)); s.flush()


def test_analyze_reports_operating_points(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
        v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2); s.flush()
        fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a"*64); s.add(fr1)
        fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b"*64); s.add(fr2); s.flush()
        pa = Person(name="A"); pb = Person(name="B"); s.add(pa); s.add(pb); s.flush()
        # person A across two videos (genuine cross-video), person B distinct
        _face(s, v1.id, fr1.id, 0, _axis(0), pa.id)
        _face(s, v2.id, fr2.id, 1, _axis(0), pa.id)
        _face(s, v1.id, fr1.id, 2, _axis(50), pb.id)
        _face(s, v2.id, fr2.id, 3, _axis(50), pb.id)
        s.commit()
        rep = analyze(s)
    assert rep["persons_total"] == 2
    assert rep["cross_video_pairs"] >= 1
    # genuine and impostor both measured under max-over-reps operator
    assert "genuine_cross_video" in rep and "impostor" in rep
    assert "operating_points" in rep
    assert "far_1pct" in rep["operating_points"] and "eer" in rep["operating_points"]
    # A's cross-video genuine cosine ~1.0; impostor (A vs B reps) ~0.0
    assert rep["genuine_cross_video"]["p50"] > 0.9
    assert rep["impostor"]["p95"] < 0.5
