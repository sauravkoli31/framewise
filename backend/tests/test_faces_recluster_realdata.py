import cv2
from pathlib import Path
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import pack_embedding
from framewise.faces.pipeline import process_frame
from framewise.faces.cluster import recluster

FACES = Path(__file__).resolve().parents[2] / "fixtures" / "faces"
LABELS = [("personA_1.jpg", "A"), ("personA_2.jpg", "A"),
          ("personB_1.jpg", "B"), ("personB_2.jpg", "B")]


def test_real_faces_cluster_into_two_pure_people(tmp_path):
    if not (FACES / "personA_1.jpg").exists():
        import pytest; pytest.skip("face fixtures missing")
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        truth = {}
        for idx, (fname, ident) in enumerate(LABELS):
            results = process_frame(cv2.imread(str(FACES / fname)))
            assert results, f"no face detected in fixture {fname}"
            r = results[0]
            f = Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox="[]", det_score=float(r.det_score),
                     crop_sha=f"{idx:064d}", embedding=pack_embedding(r.embedding), quality_flags=0, aligned=True)
            s.add(f); s.flush(); truth[f.id] = ident
        recluster(s, min_cluster_size=2); s.commit()
        # exactly 2 people, each pure (all members share one ground-truth identity)
        people = list(s.scalars(select(Person)))
        assert len(people) == 2
        for p in people:
            members = list(s.scalars(select(Face).where(Face.person_id == p.id)))
            idents = {truth[f.id] for f in members}
            assert len(idents) == 1 and len(members) == 2
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id.is_(None))) == 0
