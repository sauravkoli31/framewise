from datetime import datetime, timezone

from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, WatchHistory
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
        s.add(Face(video_id=ready.id, frame_id=fr.id, det_index=1, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha="1" * 64, quality_flags=0, aligned=True, person_id=ana.id, locked=True))
        s.add(Face(video_id=ready.id, frame_id=fr.id, det_index=2, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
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


def _seed_watch(eng):
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        done = Video(source_id=src.id, abs_path="/d", content_hash="d", filename="done.mp4", status="ready")
        watching = Video(source_id=src.id, abs_path="/w", content_hash="w", filename="watching.mp4",
                         status="ready", duration=100.0)
        s.add_all([done, watching]); s.flush()
        # watched_at set explicitly (column is not-null); `watching` is more recent.
        s.add(WatchHistory(video_id=done.id, position_s=99.0, completed=True,
                           watched_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))
        s.add(WatchHistory(video_id=watching.id, position_s=42.0, completed=False,
                           watched_at=datetime(2026, 2, 1, tzinfo=timezone.utc)))
        s.commit()
        return watching.id


def test_continue_returns_most_recent_incomplete(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    wid = _seed_watch(eng)
    data = client.get("/api/library/continue").json()["data"]
    assert data["item"]["id"] == wid
    assert data["item"]["filename"] == "watching.mp4"
    assert data["item"]["position_s"] == 42.0
    assert data["item"]["duration"] == 100.0


def test_continue_picks_most_recent_among_incomplete(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        older = Video(source_id=src.id, abs_path="/o", content_hash="o", filename="older.mp4",
                      status="ready", duration=60.0)
        newer = Video(source_id=src.id, abs_path="/n", content_hash="n", filename="newer.mp4",
                      status="ready", duration=80.0)
        done = Video(source_id=src.id, abs_path="/d", content_hash="d", filename="done.mp4",
                     status="ready", duration=50.0)
        s.add_all([older, newer, done]); s.flush()
        s.add(WatchHistory(video_id=older.id, position_s=10.0, completed=False,
                           watched_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))
        s.add(WatchHistory(video_id=newer.id, position_s=30.0, completed=False,
                           watched_at=datetime(2026, 3, 1, tzinfo=timezone.utc)))
        s.add(WatchHistory(video_id=done.id, position_s=49.0, completed=True,
                           watched_at=datetime(2026, 4, 1, tzinfo=timezone.utc)))
        s.commit()
        newer_id = newer.id
    data = client.get("/api/library/continue").json()["data"]
    assert data["item"]["id"] == newer_id
    assert data["item"]["filename"] == "newer.mp4"


def test_continue_empty_when_nothing_in_progress(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    r = client.get("/api/library/continue")
    assert r.status_code == 200
    assert r.json()["data"]["item"] is None
