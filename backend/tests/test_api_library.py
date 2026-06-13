from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed_stats(eng):
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        ana = Person(name="Ana"); s.add(ana); s.flush()
        ready = Video(source_id=src.id, abs_path="/a", content_hash="a", filename="a.mp4", status="ready")
        pending = Video(source_id=src.id, abs_path="/b", content_hash="b", filename="b.mp4", status="pending")
        deleted = Video(source_id=src.id, abs_path="/c", content_hash="c", filename="c.mp4",
                        status="ready", deleted=True)
        s.add_all([ready, pending, deleted]); s.flush()
        fr = DetectionFrame(video_id=ready.id, ts_seconds=1, image_sha="z" * 64); s.add(fr); s.flush()
        # one confirmed (locked, named) face, one ignored face (excluded)
        s.add(Face(video_id=ready.id, frame_id=fr.id, det_index=1, bbox="[]", det_score=0.9,
                   crop_sha="1" * 64, quality_flags=0, aligned=True, person_id=ana.id, locked=True))
        s.add(Face(video_id=ready.id, frame_id=fr.id, det_index=2, bbox="[]", det_score=0.9,
                   crop_sha="2" * 64, quality_flags=0, aligned=True, ignored=True))
        s.commit()


def test_library_stats_counts_respect_filters(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    _seed_stats(eng)
    r = client.get("/api/library/stats")
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["videos"] == 1   # only ready, non-deleted
    assert data["faces"] == 1    # ignored face excluded
    assert data["people"] == 1   # one confirmed person
