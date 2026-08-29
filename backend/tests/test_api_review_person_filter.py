import numpy as np
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import (Base, Source, Video, DetectionFrame, Face,
                                 FaceCluster, Person)
from framewise.db.session import make_session_factory
from framewise.contracts.embeddings import embedding_vector, l2_normalize


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _unit(*, x0: float) -> np.ndarray:
    """Unit 512-vec whose cosine with the [1,0,...] basis vector is x0."""
    v = np.zeros(512, dtype=np.float32); v[0] = x0
    if x0 < 1.0:
        v[1] = float(np.sqrt(max(0.0, 1.0 - x0 * x0)))
    return l2_normalize(v)


def _seed(eng):
    """Mom (confirmed) + three unreviewed clusters: a strong Mom match, a
    'possible' Mom match (cosine 0.35, below the likely line), and an unrelated
    cluster. Returns (mom_id, strong_cid, possible_cid, other_cid)."""
    mom_v = _unit(x0=1.0)
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        mom = Person(name="Mom"); s.add(mom); s.flush()
        # Confirmed: locked faces assigned to Mom.
        for i in range(3):
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                       crop_sha=f"{i:064d}", embedding=embedding_vector(mom_v), quality_flags=0,
                       aligned=True, person_id=mom.id, locked=True))
        s.flush()
        def add_cluster(centroid, det_start):
            c = FaceCluster(size=1, status="unreviewed", version=1,
                            centroid=embedding_vector(centroid)); s.add(c); s.flush()
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=det_start, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                       crop_sha=f"{det_start:064d}", embedding=embedding_vector(centroid),
                       quality_flags=0, aligned=True, cluster_id=c.id)); s.flush()
            return c.id
        strong_cid   = add_cluster(_unit(x0=1.0),  10)   # cosine 1.0   -> strong
        possible_cid = add_cluster(_unit(x0=0.35), 20)   # cosine 0.35  -> possible
        other_cid    = add_cluster(_unit(x0=0.0),  30)   # cosine 0.0   -> no match
        s.commit()
        return mom.id, strong_cid, possible_cid, other_cid


def test_filter_returns_only_strong_likely_top_matches(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        mom_id, strong_cid, possible_cid, other_cid = _seed(eng)
        data = client.get(f"/api/clusters/review?suggested_person={mom_id}").json()["data"]
        cids = [it["cluster_id"] for it in data["items"]]
        assert cids == [strong_cid]                 # only the strong match
        assert possible_cid not in cids             # 'possible' excluded
        assert other_cid not in cids                # non-match excluded
        assert data["total"] == 1
    finally:
        get_engine.cache_clear()


def test_unfiltered_review_unchanged(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        _seed(eng)
        data = client.get("/api/clusters/review").json()["data"]
        assert data["total"] == 3                   # all three unreviewed clusters
        assert len(data["items"]) == 3
    finally:
        get_engine.cache_clear()


def test_filter_unknown_person_is_empty(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        _seed(eng)
        r = client.get("/api/clusters/review?suggested_person=999999")
        assert r.status_code == 200
        data = r.json()["data"]
        assert data["items"] == [] and data["total"] == 0
    finally:
        get_engine.cache_clear()


def test_filter_orders_candidates_by_score_desc(monkeypatch, tmp_path):
    from framewise.db.models import (Base, Source, Video, DetectionFrame, Face,
                                     FaceCluster, Person)
    from framewise.db.session import make_session_factory
    from framewise.contracts.embeddings import embedding_vector
    client, eng = _client(monkeypatch, tmp_path)
    try:
        mom_v = _unit(x0=1.0)
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            mom = Person(name="Mom"); s.add(mom); s.flush()
            for i in range(3):
                s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                           crop_sha=f"{i:064d}", embedding=embedding_vector(mom_v), quality_flags=0,
                           aligned=True, person_id=mom.id, locked=True))
            s.flush()
            # Two likely matches: weaker (cosine 0.40) seeded FIRST, stronger (1.0) second.
            ids = []
            for cos, det in ((0.40, 10), (1.0, 20)):
                c = FaceCluster(size=1, status="unreviewed", version=1,
                                centroid=embedding_vector(_unit(x0=cos))); s.add(c); s.flush()
                s.add(Face(video_id=v.id, frame_id=fr.id, det_index=det, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                           crop_sha=f"{det:064d}", embedding=embedding_vector(_unit(x0=cos)),
                           quality_flags=0, aligned=True, cluster_id=c.id)); s.flush()
                ids.append(c.id)
            s.commit()
        weak_cid, strong_cid = ids
        data = client.get(f"/api/clusters/review?suggested_person={mom.id}").json()["data"]
        cids = [it["cluster_id"] for it in data["items"]]
        assert cids == [strong_cid, weak_cid]   # higher score first, not insertion order
    finally:
        get_engine.cache_clear()
