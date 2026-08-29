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


def _seed(eng):
    """v1 has a confirmed person (Mom, 2 faces + 1 ignored) and one unnamed group
    (cluster, 2 faces). Mom also appears in v2 (to prove untag is video-scoped)."""
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v1 = Video(source_id=src.id, abs_path="/v1", content_hash="v1", filename="v1.mp4", status="ready")
        v2 = Video(source_id=src.id, abs_path="/v2", content_hash="v2", filename="v2.mp4", status="ready")
        s.add_all([v1, v2]); s.flush()
        fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a" * 64)
        fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b" * 64)
        s.add_all([fr1, fr2]); s.flush()
        mom = Person(name="Mom"); s.add(mom); s.flush()
        cl = FaceCluster(size=2, status="unreviewed", version=1); s.add(cl); s.flush()
        n = [0]

        def face(v, fr, score=0.9, **kw):
            n[0] += 1
            f = Face(video_id=v.id, frame_id=fr.id, det_index=n[0], bbox=[0.0, 0.0, 1.0, 1.0], det_score=score,
                     crop_sha=f"{n[0]:064d}", quality_flags=0, aligned=True, **kw)
            s.add(f); s.flush(); return f

        face(v1, fr1, score=0.95, person_id=mom.id, locked=True)
        face(v1, fr1, score=0.80, person_id=mom.id, locked=True)
        face(v2, fr2, person_id=mom.id, locked=True)               # Mom is also in v2
        face(v1, fr1, score=0.70, cluster_id=cl.id)                # unnamed group
        face(v1, fr1, score=0.60, cluster_id=cl.id)
        face(v1, fr1, person_id=mom.id, locked=True, ignored=True)  # ignored -> excluded
        s.commit()
        return {"v1": v1.id, "v2": v2.id, "mom": mom.id, "cluster": cl.id}


def test_video_people_lists_named_and_unnamed_groups(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        items = client.get(f"/api/videos/{d['v1']}/people").json()["data"]["items"]
        assert {it["kind"] for it in items} == {"person", "group"}
        mom = next(it for it in items if it["kind"] == "person")
        assert mom["person_id"] == d["mom"] and mom["name"] == "Mom"
        assert mom["face_count"] == 2 and mom["cover_crop_sha"] is not None  # ignored face excluded
        grp = next(it for it in items if it["kind"] == "group")
        assert grp["cluster_id"] == d["cluster"] and grp["name"] is None
        assert grp["face_count"] == 2 and grp["version"] == 1
    finally:
        get_engine.cache_clear()


def test_group_faces_are_scoped_to_the_video(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        grp = client.get(f"/api/videos/{d['v1']}/group-faces",
                         params={"cluster_id": d["cluster"]}).json()["data"]["faces"]
        assert len(grp) == 2
        mom = client.get(f"/api/videos/{d['v1']}/group-faces",
                         params={"person_id": d["mom"]}).json()["data"]["faces"]
        assert len(mom) == 2   # the ignored face is not returned
    finally:
        get_engine.cache_clear()


def test_untag_removes_person_from_this_video_only_and_is_undoable(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        d = _seed(eng)
        r = client.post(f"/api/videos/{d['v1']}/untag", json={"person_id": d["mom"]})
        assert r.status_code == 200, r.text
        token = r.json()["data"]["undo_token"]
        assert r.json()["data"]["untagged"] == 2

        v1 = client.get(f"/api/videos/{d['v1']}/people").json()["data"]["items"]
        assert all(it.get("person_id") != d["mom"] for it in v1)        # gone from v1
        v2 = client.get(f"/api/videos/{d['v2']}/people").json()["data"]["items"]
        assert any(it.get("person_id") == d["mom"] for it in v2)        # still in v2

        client.post("/api/actions/undo", json={"undo_token": token})
        v1b = client.get(f"/api/videos/{d['v1']}/people").json()["data"]["items"]
        assert any(it.get("person_id") == d["mom"] for it in v1b)       # restored
    finally:
        get_engine.cache_clear()
