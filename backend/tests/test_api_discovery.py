from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def test_feed_hides_empty_rows_and_lists_recent(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path="/x"); s.add(src); s.flush()
            s.add(Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a.mp4", status="ready"))
            s.commit()
        rows = client.get("/api/discovery/feed").json()["data"]["rows"]
        titles = {r["title"] for r in rows}
        assert "Recently added" in titles
        assert all(len(r["videos"]) > 0 for r in rows)
    finally:
        get_engine.cache_clear()


def test_feed_empty_when_no_videos(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        assert client.get("/api/discovery/feed").json()["data"]["rows"] == []
    finally:
        get_engine.cache_clear()
