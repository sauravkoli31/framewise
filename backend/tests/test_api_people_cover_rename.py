from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed_person(eng):
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        p = Person(name="Mom"); s.add(p); s.flush()
        f = Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                 crop_sha="c"*64, quality_flags=0, aligned=True, person_id=p.id,
                 locked=True); s.add(f); s.flush()   # locked => user-confirmed person
        p.cover_face_id = f.id
        s.commit(); return p.id


def test_people_list_includes_cover_crop_sha(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        _seed_person(eng)
        item = client.get("/api/people").json()["data"]["items"][0]
        assert item["cover_crop_sha"] == "c"*64
    finally:
        get_engine.cache_clear()


def test_rename_person(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        pid = _seed_person(eng)
        h = {"origin": "http://localhost"}
        r = client.post(f"/api/people/{pid}/rename", json={"name": "Mum"}, headers=h)
        assert r.status_code == 200 and r.json()["data"]["name"] == "Mum"
        assert client.get("/api/people").json()["data"]["items"][0]["name"] == "Mum"
        assert client.post(f"/api/people/{pid}/rename", json={"name": "  "}, headers=h).status_code == 400
        assert client.post("/api/people/999999/rename", json={"name": "X"}, headers=h).status_code == 404
    finally:
        get_engine.cache_clear()
