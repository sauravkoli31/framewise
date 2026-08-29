import numpy as np
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.db.session import make_session_factory
from framewise.contracts.embeddings import embedding_vector, l2_normalize


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def test_people_reports_distinct_video_count(monkeypatch, tmp_path):
    """A confirmed person's card should report the number of distinct VIDEOS the
    person was seen in, not the raw face/image count."""
    client, eng = _client(monkeypatch, tmp_path)
    e = l2_normalize(np.array([1.0] + [0.0] * 511, dtype=np.float32))
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        p = Person(name="Rahul"); s.add(p); s.flush()

        def vid(name):
            v = Video(source_id=src.id, abs_path=f"/{name}", content_hash=name,
                      filename=name, status="ready"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a" * 64)
            s.add(fr); s.flush()
            return v, fr

        v1, f1 = vid("a.mp4"); v2, f2 = vid("b.mp4")
        # 3 faces but across only 2 distinct videos
        for (v, fr, i) in [(v1, f1, 0), (v1, f1, 1), (v2, f2, 0)]:
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                       crop_sha=f"{v.id}{i:063d}", embedding=embedding_vector(e),
                       quality_flags=0, aligned=True, person_id=p.id, locked=True))
        s.commit()

    items = client.get("/api/people").json()["data"]["items"]
    person = next(it for it in items if it["name"] == "Rahul")
    assert person["face_count"] == 3      # 3 faces
    assert person["video_count"] == 2     # across only 2 distinct videos
