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


def _seed(eng):
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        ana = Person(name="Ana", cover_face_id=None); s.add(ana); s.flush()
        v = Video(source_id=src.id, abs_path="/v", content_hash="v", filename="v.mp4", status="ready")
        s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z" * 64); s.add(fr); s.flush()
        cover = Face(video_id=v.id, frame_id=fr.id, det_index=1, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                     crop_sha="c" * 64, quality_flags=0, aligned=True, person_id=ana.id, locked=True)
        s.add(cover); s.flush()
        ana.cover_face_id = cover.id
        s.commit()
        return v.id


def test_include_people_off_by_default(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path); _seed(eng)
    item = client.get("/api/videos").json()["data"]["items"][0]
    assert "people" not in item


def test_include_people_returns_top_people(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path); _seed(eng)
    item = client.get("/api/videos?include_people=true").json()["data"]["items"][0]
    assert item["people"] == [{"id": 1, "name": "Ana", "cover_sha": "c" * 64}]


def _seed_cap_tiebreaker(eng):
    """Seed one ready video with four confirmed people having varied face counts.

    Insertion order: Alpha, Bravo, Charlie, Delta (so Bravo.id < Charlie.id).
    Face counts: Alpha=3, Bravo=2, Charlie=2, Delta=1.
    Cap=3 → Delta dropped; tiebreaker by Person.id keeps Bravo before Charlie.
    Expected order: ["Alpha", "Bravo", "Charlie"].
    """
    with make_session_factory(eng)() as s:
        src = Source(label="cap", root_path="/cap"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/cap/v.mp4", content_hash="cap",
                  filename="cap.mp4", status="ready")
        s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="f" * 64)
        s.add(fr); s.flush()

        # Create people in insertion order so Alpha.id < Bravo.id < Charlie.id < Delta.id.
        alpha  = Person(name="Alpha",   cover_face_id=None); s.add(alpha);   s.flush()
        bravo  = Person(name="Bravo",   cover_face_id=None); s.add(bravo);   s.flush()
        charlie = Person(name="Charlie", cover_face_id=None); s.add(charlie); s.flush()
        delta  = Person(name="Delta",   cover_face_id=None); s.add(delta);   s.flush()

        def _face(person, det_idx, sha_char):
            return Face(video_id=v.id, frame_id=fr.id, det_index=det_idx,
                        bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                        crop_sha=sha_char * 64, quality_flags=0, aligned=True,
                        person_id=person.id, locked=True, ignored=False)

        # Alpha: 3 faces (det_index 0, 1, 2)
        fa0 = _face(alpha, 0, "a"); s.add(fa0); s.flush()
        fa1 = _face(alpha, 1, "b"); s.add(fa1); s.flush()
        fa2 = _face(alpha, 2, "c"); s.add(fa2); s.flush()
        alpha.cover_face_id = fa0.id

        # Bravo: 2 faces (det_index 3, 4)
        fb0 = _face(bravo, 3, "d"); s.add(fb0); s.flush()
        fb1 = _face(bravo, 4, "e"); s.add(fb1); s.flush()
        bravo.cover_face_id = fb0.id

        # Charlie: 2 faces (det_index 5, 6) — ties Bravo on count; higher id → sorts after
        fc0 = _face(charlie, 5, "g"); s.add(fc0); s.flush()
        fc1 = _face(charlie, 6, "h"); s.add(fc1); s.flush()
        charlie.cover_face_id = fc0.id

        # Delta: 1 face (det_index 7) — fewest, gets cut by cap=3
        fd0 = _face(delta, 7, "i"); s.add(fd0); s.flush()
        delta.cover_face_id = fd0.id

        s.commit()
        return v.id


def test_cap_and_tiebreaker_ordering(monkeypatch, tmp_path):
    """Cap=3 is enforced and tied face-counts are broken by Person.id (ascending)."""
    client, eng = _client(monkeypatch, tmp_path)
    _seed_cap_tiebreaker(eng)
    item = client.get("/api/videos?include_people=true").json()["data"]["items"][0]
    people = item["people"]
    assert len(people) == 3, f"expected cap=3, got {len(people)}: {people}"
    assert [p["name"] for p in people] == ["Alpha", "Bravo", "Charlie"]
