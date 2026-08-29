import numpy as np
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster
from framewise.contracts.embeddings import embedding_vector, l2_normalize


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed_cluster(eng):
    from framewise.db.session import make_session_factory
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        p = Person(name="Person 1"); s.add(p); s.flush()
        c = FaceCluster(person_id=p.id, size=3, status="unreviewed", version=1); s.add(c); s.flush()
        e = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
        for i in range(3):
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                       crop_sha=f"{i:064d}", embedding=embedding_vector(e), quality_flags=0,
                       aligned=True, person_id=p.id, cluster_id=c.id))
        s.commit()
        return c.id, c.version


def test_review_list_and_name_and_undo(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        cid, ver = _seed_cluster(eng)
        lst = client.get("/api/clusters/review").json()["data"]["items"]
        assert any(c["cluster_id"] == cid for c in lst)
        r = client.post(f"/api/clusters/{cid}/name", json={"version": ver, "name": "Mom"},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 200
        tok = r.json()["data"]["undo_token"]
        # stale version -> 409
        r2 = client.post(f"/api/clusters/{cid}/name", json={"version": ver, "name": "X"},
                         headers={"origin": "http://localhost"})
        assert r2.status_code == 409 and r2.json()["error"]["code"] == "cluster_superseded"
        u = client.post("/api/actions/undo", json={"undo_token": tok},
                        headers={"origin": "http://localhost"})
        assert u.status_code == 200
    finally:
        get_engine.cache_clear()


def test_review_item_reports_distinct_video_count(monkeypatch, tmp_path):
    """`videos` is the count of DISTINCT videos a cluster's faces appear in,
    not the face count: 3 faces spread across 2 videos -> videos=2, size=3."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        from framewise.db.session import make_session_factory
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a")
            v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b")
            s.add(v1); s.add(v2); s.flush()
            f1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a" * 64)
            f2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b" * 64)
            s.add(f1); s.add(f2); s.flush()
            p = Person(name="P"); s.add(p); s.flush()
            c = FaceCluster(person_id=p.id, size=3, status="unreviewed", version=1)
            s.add(c); s.flush()
            e = l2_normalize(np.array([1.0] + [0.0] * 511, dtype=np.float32))
            # 2 faces in v1, 1 face in v2 -> 3 faces across 2 distinct videos
            for vid, fr, di in [(v1.id, f1.id, 0), (v1.id, f1.id, 1), (v2.id, f2.id, 0)]:
                s.add(Face(video_id=vid, frame_id=fr, det_index=di, bbox=[0.0, 0.0, 1.0, 1.0],
                           det_score=0.9, crop_sha=f"{(vid * 10 + di):064d}",
                           embedding=embedding_vector(e), quality_flags=0,
                           aligned=True, person_id=p.id, cluster_id=c.id))
            s.commit()
            cid = c.id
        item = next(it for it in client.get("/api/clusters/review").json()["data"]["items"]
                    if it["cluster_id"] == cid)
        assert item["videos"] == 2
        assert item["faces"] == 3
        assert item["size"] == 3

        # `size` is historical cluster metadata; `faces` reflects live membership.
        from framewise.db.session import make_session_factory
        with make_session_factory(eng)() as s:
            face = s.query(Face).filter(Face.cluster_id == cid).first()
            face.cluster_id = None
            s.commit()
        item = next(it for it in client.get("/api/clusters/review").json()["data"]["items"]
                    if it["cluster_id"] == cid)
        assert item["faces"] == 2
        assert item["size"] == 3
    finally:
        get_engine.cache_clear()
