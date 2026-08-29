"""Regression: provisional persons auto-created by clustering (unlocked faces)
must NOT appear in /people, video_detail, or name search — only user-confirmed
people (with locked faces) do. Guards the refine fix that stopped the People page
and name comboboxes from filling with junk "Person N" rows."""
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, FaceCluster, Person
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


def _seed(eng):
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a.mp4",
                  status="ready"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        # Provisional: a clustering-created person + unreviewed cluster, faces UNLOCKED.
        prov = Person(name="Person 1"); s.add(prov); s.flush()
        pc = FaceCluster(person_id=prov.id, size=1, status="unreviewed"); s.add(pc); s.flush()
        s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha="p"*64, quality_flags=0, aligned=True,
                   person_id=prov.id, cluster_id=pc.id, locked=False))
        # Confirmed: a user-named person, faces LOCKED.
        named = Person(name="Alice"); s.add(named); s.flush()
        s.add(Face(video_id=v.id, frame_id=fr.id, det_index=1, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha="a"*64, quality_flags=0, aligned=True,
                   person_id=named.id, locked=True))
        s.commit()
        return v.id, prov.id, named.id


def test_people_excludes_provisional(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        vid, prov_id, named_id = _seed(eng)
        people = client.get("/api/people").json()["data"]["items"]
        ids = {p["id"] for p in people}
        assert named_id in ids                      # confirmed person shown
        assert prov_id not in ids                   # provisional person hidden
        assert all(p["name"] != "Person 1" for p in people)
    finally:
        get_engine.cache_clear()


def test_video_detail_and_search_exclude_provisional(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        vid, prov_id, named_id = _seed(eng)
        detail = client.get(f"/api/videos/{vid}").json()["data"]
        det_ids = {p["id"] for p in detail["people"]}
        assert named_id in det_ids and prov_id not in det_ids
        # name search: "alice" finds the video; "person" (provisional name) does not
        assert vid in {x["id"] for x in client.get("/api/videos?q=alice").json()["data"]["items"]}
        assert vid not in {x["id"] for x in client.get("/api/videos?q=person").json()["data"]["items"]}
    finally:
        get_engine.cache_clear()
