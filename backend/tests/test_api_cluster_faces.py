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


def test_cluster_faces_returns_crops_best_first(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            c = FaceCluster(size=2, status="unreviewed", version=1); s.add(c); s.flush()
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.7,
                       crop_sha="a"*64, quality_flags=0, aligned=True, cluster_id=c.id))
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=1, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.95,
                       crop_sha="b"*64, quality_flags=0, aligned=True, cluster_id=c.id))
            s.commit(); cid = c.id
        data = client.get(f"/api/clusters/{cid}/faces").json()["data"]
        assert [f["crop_sha"] for f in data["faces"]] == ["b"*64, "a"*64]
        assert all("id" in f and "det_score" in f for f in data["faces"])
        assert data["next_cursor"] is None
    finally:
        get_engine.cache_clear()


def test_cluster_faces_unknown_cluster_empty(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        assert client.get("/api/clusters/999/faces").json()["data"]["faces"] == []
    finally:
        get_engine.cache_clear()
