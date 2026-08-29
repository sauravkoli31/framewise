import os
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster, FaceConstraint
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.review import eject_faces


def test_eject_unassigns_and_adds_cannot_link(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        c = FaceCluster(person_id=p.id, size=4, status="unreviewed", version=1); s.add(c); s.flush()
        ids = []
        for i in range(4):
            e = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
            f = Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                     crop_sha=f"{i:064d}", embedding=embedding_vector(e), quality_flags=0,
                     aligned=True, person_id=p.id, cluster_id=c.id); s.add(f); s.flush(); ids.append(f.id)
        s.commit()
        res = eject_faces(s, c.id, c.version, [ids[0], ids[1]])
        s.commit()
        # ejected faces back to unassigned; kept faces stay
        assert s.get(Face, ids[0]).person_id is None and s.get(Face, ids[0]).cluster_id is None
        assert s.get(Face, ids[2]).person_id == p.id
        # cannot-link recorded between an ejected face and a kept face
        assert s.scalar(select(func.count()).select_from(FaceConstraint).where(FaceConstraint.type == "CANNOT")) >= 1
        assert "undo_token" in res


def test_eject_snapshots_cluster_state(tmp_path):
    """Cluster snapshot is stored so undo can restore exact version/status."""
    import json
    from framewise.db.models import ActionLog
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        c = FaceCluster(person_id=p.id, size=3, status="unreviewed", version=1); s.add(c); s.flush()
        ids = []
        for i in range(3):
            e = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
            f = Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                     crop_sha=f"{i:064d}", embedding=embedding_vector(e), quality_flags=0,
                     aligned=True, person_id=p.id, cluster_id=c.id); s.add(f); s.flush(); ids.append(f.id)
        s.commit()
        pre_version = c.version; pre_status = c.status
        eject_faces(s, c.id, c.version, [ids[0]])
        s.commit()
        log = s.scalar(select(ActionLog))
        snap = json.loads(log.snapshot)
        # cluster snapshot must have been captured BEFORE the bump
        assert snap["clusters"][0]["version"] == pre_version
        assert snap["clusters"][0]["status"] == pre_status
