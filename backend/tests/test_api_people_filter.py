import numpy as np
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.db.session import make_session_factory
from framewise.contracts.embeddings import pack_embedding, l2_normalize


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed(eng):
    e = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        rahul = Person(name="Rahul"); mom = Person(name="Mom"); s.add_all([rahul, mom]); s.flush()
        def vid(name):
            v = Video(source_id=src.id, abs_path=f"/{name}", content_hash=name, filename=name,
                      status="ready"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
            return v, fr
        def face(v, fr, p, i):
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9,
                       crop_sha=f"{v.id}{i:063d}", embedding=pack_embedding(e), quality_flags=0,
                       aligned=True, person_id=p.id))
        v1, f1 = vid("both.mp4"); face(v1, f1, rahul, 0); face(v1, f1, mom, 1)   # both
        v2, f2 = vid("rahul.mp4"); face(v2, f2, rahul, 0)                          # rahul only
        s.commit()
        return rahul.id, mom.id, v1.id, v2.id


def test_people_and_filter_together(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        rid, mid, v_both, v_rahul = _seed(eng)
        people = client.get("/api/people").json()["data"]["items"]
        assert {p["name"] for p in people} >= {"Rahul", "Mom"}
        # AND: only the video with BOTH
        a = client.get(f"/api/videos?people={rid},{mid}&match=AND").json()["data"]["items"]
        assert [x["id"] for x in a] == [v_both]
        # OR: both videos
        o = client.get(f"/api/videos?people={rid},{mid}&match=OR").json()["data"]["items"]
        assert {x["id"] for x in o} == {v_both, v_rahul}
    finally:
        get_engine.cache_clear()
