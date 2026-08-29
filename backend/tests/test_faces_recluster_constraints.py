import os
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, FaceConstraint
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.cluster import recluster


def _seed_close_pair(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
    # 6 faces with IDENTICAL embeddings — HDBSCAN groups all as one cluster
    # (zero pairwise distances = single dense cluster guaranteed by allow_single_cluster=True).
    base = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
    ids = []
    for i in range(6):
        f = Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                 crop_sha=f"{i:064d}", embedding=embedding_vector(base), quality_flags=0, aligned=True)
        s.add(f); s.flush(); ids.append(f.id)
    return ids


def test_recluster_respects_cannot_link(tmp_path):
    """cannot-link constraint between two faces in the same HDBSCAN cluster splits
    them into different persons. Faces are identical so all land in one cluster."""
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        ids = _seed_close_pair(s)
        # user says faces[0] and faces[3] are NOT the same person
        s.add(FaceConstraint(face_a=ids[0], face_b=ids[3], type="CANNOT")); s.commit()
        recluster(s, min_cluster_size=2); s.commit()
        f0 = s.get(Face, ids[0]); f3 = s.get(Face, ids[3])
        # both clustered, but NOT into the same person (cannot-link honored)
        assert f0.person_id is not None and f3.person_id is not None
        assert f0.person_id != f3.person_id


def test_recluster_skips_ignored_faces(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        ids = _seed_close_pair(s)
        for fid in ids[:2]:
            s.get(Face, fid).ignored = True
        s.commit()
        recluster(s, min_cluster_size=2); s.commit()
        # ignored faces never get a person
        assert s.get(Face, ids[0]).person_id is None
        assert s.scalar(
            select(func.count()).select_from(Face)
            .where(Face.ignored == True, Face.person_id.is_not(None))  # noqa: E712
        ) == 0
