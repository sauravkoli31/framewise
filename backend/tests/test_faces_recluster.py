import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.cluster import recluster


def _seed_groups(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
    centers = [np.array([1.0]+[0.0]*511), np.array([0.0,1.0]+[0.0]*510)]
    idx = 0
    for c in centers:
        for k in range(4):                       # 4 faces per group
            jit = c + 0.02*np.random.RandomState(idx).randn(512)
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox="[]", det_score=0.9,
                       crop_sha=f"{idx:064d}", embedding=pack_embedding(l2_normalize(jit.astype(np.float32))),
                       quality_flags=0, aligned=True)); idx += 1
    # one far outlier -> HDBSCAN noise
    out = l2_normalize(np.array([0.0,0.0,1.0]+[0.0]*509, dtype=np.float32))
    s.add(Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox="[]", det_score=0.9,
               crop_sha=f"{idx:064d}", embedding=pack_embedding(out), quality_flags=0, aligned=True))
    s.flush()


def test_recluster_forms_two_persons_and_leaves_noise(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        _seed_groups(s); s.commit()
        recluster(s, min_cluster_size=3); s.commit()
        # two provisional people, each with 4 faces
        people = list(s.scalars(select(Person)))
        assert len(people) == 2
        sizes = sorted(s.scalar(select(func.count()).select_from(Face).where(Face.person_id == p.id)) for p in people)
        assert sizes == [4, 4]
        # the outlier stays unassigned (noise)
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id.is_(None))) == 1
        # one FaceCluster per person, status unreviewed, has a medoid
        clusters = list(s.scalars(select(FaceCluster)))
        assert len(clusters) == 2
        assert all(c.status == "unreviewed" and c.size == 4 and c.medoid_face_ids for c in clusters)


def test_recluster_is_idempotent_and_churn_free(tmp_path):
    # re-running recluster must not create new people or move any already-assigned
    # face (person_id is authoritative; recluster only touches unassigned faces).
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        _seed_groups(s); s.commit()
        recluster(s, min_cluster_size=3); s.commit()
        people1 = sorted(p.id for p in s.scalars(select(Person)))
        memb1 = {f.id: f.person_id for f in s.scalars(select(Face))}
        recluster(s, min_cluster_size=3); s.commit()
        people2 = sorted(p.id for p in s.scalars(select(Person)))
        memb2 = {f.id: f.person_id for f in s.scalars(select(Face))}
        assert people2 == people1   # no new provisional people on re-run
        assert memb2 == memb1       # no assigned face moved (churn-free)
