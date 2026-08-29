import os
import cv2
from pathlib import Path
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import embedding_vector
from framewise.faces.pipeline import process_frame
from framewise.faces.cluster import recluster

FACES = Path(__file__).resolve().parents[2] / "fixtures" / "faces"
LABELS = [("personA_1.jpg", "A"), ("personA_2.jpg", "A"),
          ("personB_1.jpg", "B"), ("personB_2.jpg", "B")]


def test_real_faces_cluster_into_two_pure_people(tmp_path):
    if not (FACES / "personA_1.jpg").exists():
        import pytest; pytest.skip("face fixtures missing")
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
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
            f = Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox=[0.0, 0.0, 1.0, 1.0], det_score=float(r.det_score),
                     crop_sha=f"{idx:064d}", embedding=embedding_vector(r.embedding), quality_flags=0, aligned=True)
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


def test_same_person_across_videos_one_person_two_identities_separate(tmp_path):
    """Real ArcFace embeddings: personA split across two 'videos' and personB
    across two 'videos'. After recluster + auto_merge: exactly 2 pure people
    (A->1, B->1) and A is NEVER merged with B (false-merge negative check)."""
    if not (FACES / "personA_1.jpg").exists():
        import pytest; pytest.skip("face fixtures missing")
    from framewise.faces.merge import auto_merge_persons
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
        v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2); s.flush()
        fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a"*64); s.add(fr1)
        fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b"*64); s.add(fr2); s.flush()
        # personA_1 + personB_1 in "video 1"; personA_2 + personB_2 in "video 2"
        placement = [("personA_1.jpg", "A", v1, fr1), ("personB_1.jpg", "B", v1, fr1),
                     ("personA_2.jpg", "A", v2, fr2), ("personB_2.jpg", "B", v2, fr2)]
        truth = {}
        for idx, (fname, ident, v, fr) in enumerate(placement):
            r = process_frame(cv2.imread(str(FACES / fname)))[0]
            f = Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox=[0.0, 0.0, 1.0, 1.0],
                     det_score=float(r.det_score), crop_sha=f"{idx:064d}",
                     embedding=embedding_vector(r.embedding), quality_flags=0, aligned=True)
            s.add(f); s.flush(); truth[f.id] = ident
        recluster(s, min_cluster_size=2)
        auto_merge_persons(s)
        s.commit()
        people = list(s.scalars(select(Person)))
        assert len(people) == 2, f"expected 2 people, got {len(people)}"
        for p in people:
            idents = {truth[f.id] for f in s.scalars(select(Face).where(Face.person_id == p.id))}
            assert len(idents) == 1, "a person mixes two identities (false merge)"
