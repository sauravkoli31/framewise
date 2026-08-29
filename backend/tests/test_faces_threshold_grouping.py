import os
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, FaceCluster
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.cluster import recluster


def _setup(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_distinct_identities_form_separate_coherent_clusters(tmp_path):
    Session = _setup(tmp_path)
    rng = np.random.default_rng(0)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        # 4 distinct identities (near-orthogonal bases), 6 faces each with small noise
        identity_of = {}
        di = 0
        for ident in range(4):
            base = np.zeros(512, dtype=np.float32); base[ident] = 1.0
            for _ in range(6):
                e = l2_normalize(base + rng.normal(0, 0.02, 512).astype(np.float32))
                f = Face(video_id=v.id, frame_id=fr.id, det_index=di, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                         crop_sha=f"{di:064d}", embedding=embedding_vector(e), quality_flags=0, aligned=True)
                s.add(f); s.flush(); identity_of[f.id] = ident; di += 1
        s.commit()
        res = recluster(s); s.commit()
        clusters = list(s.scalars(select(FaceCluster)))
        assert len(clusters) == 4, f"expected 4 coherent clusters, got {len(clusters)}"
        # each cluster is pure: all its faces share one identity
        for c in clusters:
            idents = {identity_of[f.id] for f in s.scalars(select(Face).where(Face.cluster_id == c.id))}
            assert len(idents) == 1, f"cluster {c.id} mixed identities {idents}"
        # nothing dropped (each identity had >= min_cluster_size faces)
        assert s.scalar(select(func.count()).select_from(Face).where(Face.cluster_id.is_(None))) == 0
