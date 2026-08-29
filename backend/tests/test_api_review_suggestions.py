import numpy as np
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import (Base, Source, Video, DetectionFrame, Face,
                                 FaceCluster, Person)
from framewise.db.session import make_session_factory
from framewise.contracts.embeddings import embedding_vector, l2_normalize


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def test_review_list_includes_suggestions_for_confirmed_person(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            momv = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
            mom = Person(name="Mom"); s.add(mom); s.flush()
            for i in range(3):
                s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                           crop_sha=f"{i:064d}", embedding=embedding_vector(momv), quality_flags=0,
                           aligned=True, person_id=mom.id, locked=True)); s.flush()
            c = FaceCluster(size=2, status="unreviewed", version=1,
                            centroid=embedding_vector(momv)); s.add(c); s.flush()
            for i in range(3, 5):
                s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                           crop_sha=f"{i:064d}", embedding=embedding_vector(momv), quality_flags=0,
                           aligned=True, cluster_id=c.id)); s.flush()
            s.commit()
        item = client.get("/api/clusters/review").json()["data"]["items"][0]
        assert "suggestions" in item
        assert item["suggestions"][0]["name"] == "Mom"
        assert item["suggestions"][0]["confidence"] in {"strong", "likely", "possible"}
        assert item["suggestions"][0]["match_reasons"] == ["face"]
    finally:
        get_engine.cache_clear()


def test_review_list_suggestions_empty_when_no_confirmed_people(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            momv = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
            c = FaceCluster(size=2, status="unreviewed", version=1,
                            centroid=embedding_vector(momv)); s.add(c); s.flush()
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                       crop_sha="0"*64, embedding=embedding_vector(momv), quality_flags=0,
                       aligned=True, cluster_id=c.id)); s.flush()
            s.commit()
        item = client.get("/api/clusters/review").json()["data"]["items"][0]
        assert item["suggestions"] == []
    finally:
        get_engine.cache_clear()
