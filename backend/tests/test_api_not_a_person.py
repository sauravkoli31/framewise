from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import (
    Base, Source, Video, DetectionFrame, Face, Person, FaceCluster,
)
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed_cluster(eng):
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a.mp4",
                  status="ready"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a" * 64); s.add(fr); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        c = FaceCluster(person_id=p.id, size=2, status="unreviewed", version=1); s.add(c); s.flush()
        for i in range(2):
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                       crop_sha=f"{i:064d}", quality_flags=0, aligned=True,
                       person_id=p.id, cluster_id=c.id))
        s.commit()
        return c.id, c.version


def test_not_a_person_endpoint_accepts_version_in_body(monkeypatch, tmp_path):
    """POST /clusters/{cid}/not-a-person with the body the web client sends
    ({"version": N}) must succeed and return an undo token. Regression for the
    422 'request failed' from a non-embedded single Body param."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        cid, ver = _seed_cluster(eng)
        r = client.post(f"/api/clusters/{cid}/not-a-person", json={"version": ver})
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["ok"] is True
        assert "undo_token" in data["data"]
    finally:
        get_engine.cache_clear()
