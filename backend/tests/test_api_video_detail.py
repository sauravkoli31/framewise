from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, WatchHistory
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def test_video_detail_has_metadata_people_and_position(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a.mp4",
                      status="ready", duration=12.0, video_codec="h264", playable=True); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            p = Person(name="Mom"); s.add(p); s.flush()
            face = Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                        crop_sha="0"*64, quality_flags=0, aligned=True, person_id=p.id,
                        locked=True)   # locked => user-confirmed person
            s.add(face); s.flush()
            p.cover_face_id = face.id   # cover face whose crop_sha we assert below
            s.add(WatchHistory(video_id=v.id, position_s=7.5))
            s.commit(); vid = v.id; pid = p.id
        d = client.get(f"/api/videos/{vid}").json()["data"]
        assert d["id"] == vid and d["duration"] == 12.0 and d["playable"] is True
        assert any(person["id"] == pid and person["name"] == "Mom"
                   and person["cover_crop_sha"] == "0"*64 for person in d["people"])
        assert d["watch_position_s"] == 7.5
    finally:
        get_engine.cache_clear()


def test_video_detail_404(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        assert client.get("/api/videos/999").status_code == 404
    finally:
        get_engine.cache_clear()


def test_video_detail_deleted_404(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a.mp4",
                      status="ready", deleted=True); s.add(v); s.commit(); vid = v.id
        assert client.get(f"/api/videos/{vid}").status_code == 404   # tombstoned -> not found
    finally:
        get_engine.cache_clear()
