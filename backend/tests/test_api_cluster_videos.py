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


def _face(s, v, fr, c, idx, score):
    s.add(Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox=[0.0, 0.0, 1.0, 1.0], det_score=score,
               crop_sha=f"{idx}".rjust(64, "a"), quality_flags=0, aligned=True, cluster_id=c.id))


def test_cluster_videos_distinct_most_seen_first(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a.mp4")
            v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b.mp4")
            s.add_all([v1, v2]); s.flush()
            fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="z"*64)
            fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="y"*64)
            s.add_all([fr1, fr2]); s.flush()
            c = FaceCluster(size=3, status="unreviewed", version=1); s.add(c); s.flush()
            # v1 has two faces in this cluster, v2 has one -> v1 ranks first.
            _face(s, v1, fr1, c, 0, 0.9)
            _face(s, v1, fr1, c, 1, 0.8)
            _face(s, v2, fr2, c, 2, 0.7)
            s.commit(); cid = c.id
        data = client.get(f"/api/clusters/{cid}/videos").json()["data"]
        assert [vd["id"] for vd in data["videos"]] == [v1.id, v2.id]
        assert [vd["filename"] for vd in data["videos"]] == ["a.mp4", "b.mp4"]
        assert all("status" in vd and "thumb_sha" in vd for vd in data["videos"])
    finally:
        get_engine.cache_clear()


def test_cluster_videos_unknown_cluster_empty(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        assert client.get("/api/clusters/999/videos").json()["data"]["videos"] == []
    finally:
        get_engine.cache_clear()
