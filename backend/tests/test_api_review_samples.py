import json
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, FaceCluster
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def test_review_list_includes_sample_crops(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            c = FaceCluster(size=3, status="unreviewed", version=1); s.add(c); s.flush()
            fids = []
            for i in range(3):
                f = Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9 - i*0.1,
                         crop_sha=f"{i:064d}", quality_flags=0, aligned=True, cluster_id=c.id)
                s.add(f); s.flush(); fids.append(f.id)
            c.medoid_face_ids = json.dumps([fids[1]])
            s.commit()
        item = client.get("/api/clusters/review").json()["data"]["items"][0]
        assert "sample_crops" in item and len(item["sample_crops"]) >= 1
        assert item["sample_crops"][0] == f"{1:064d}"
    finally:
        get_engine.cache_clear()


def test_sample_crops_dedup_when_medoid_is_top_scoring(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            c = FaceCluster(size=3, status="unreviewed", version=1); s.add(c); s.flush()
            top = None
            for i in range(3):
                f = Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9 - i*0.1,
                         crop_sha=f"{i:064d}", quality_flags=0, aligned=True, cluster_id=c.id)
                s.add(f); s.flush()
                if i == 0:
                    top = f.id  # also the highest det_score -> appears in BOTH medoid + fill
            c.medoid_face_ids = json.dumps([top])
            s.commit()
        crops = client.get("/api/clusters/review").json()["data"]["items"][0]["sample_crops"]
        assert len(crops) == len(set(crops))   # no duplicate even though medoid == top-scoring
    finally:
        get_engine.cache_clear()


def test_sample_crops_excludes_cross_cluster_medoid(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            other = FaceCluster(size=1, status="unreviewed", version=1); s.add(other); s.flush()
            of = Face(video_id=v.id, frame_id=fr.id, det_index=9, bbox="[]", det_score=0.99,
                      crop_sha="f"*64, quality_flags=0, aligned=True, cluster_id=other.id)
            s.add(of); s.flush()
            c = FaceCluster(size=1, status="unreviewed", version=1); s.add(c); s.flush()
            own = Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox="[]", det_score=0.5,
                       crop_sha="0"*64, quality_flags=0, aligned=True, cluster_id=c.id)
            s.add(own); s.flush()
            c.medoid_face_ids = json.dumps([of.id])   # stale medoid pointing at OTHER cluster's face
            s.commit(); cid = c.id
        items = {i["cluster_id"]: i for i in client.get("/api/clusters/review").json()["data"]["items"]}
        assert "f"*64 not in items[cid]["sample_crops"]      # cross-cluster face excluded
        assert "0"*64 in items[cid]["sample_crops"]          # own face still shown
    finally:
        get_engine.cache_clear()
