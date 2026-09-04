from fastapi.testclient import TestClient

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, DetectionFrame, Face, Source, Video
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    engine = get_engine()
    Base.metadata.create_all(engine)
    return (
        TestClient(
            create_app(serve_spa=False),
            base_url="http://localhost",
            raise_server_exceptions=False,
        ),
        engine,
    )


def _seed_faces(engine, scores, *, deleted=False, sha_prefix="face"):
    with make_session_factory(engine)() as session:
        source = Source(label="source", root_path="/source")
        session.add(source)
        session.flush()
        video = Video(
            source_id=source.id,
            abs_path=f"/{sha_prefix}.mp4",
            content_hash=f"hash-{sha_prefix}",
            filename=f"{sha_prefix}.mp4",
            deleted=deleted,
        )
        session.add(video)
        session.flush()
        frame = DetectionFrame(
            video_id=video.id,
            ts_seconds=1,
            image_sha=(sha_prefix[0] * 64),
        )
        session.add(frame)
        session.flush()
        faces = []
        for index, score in enumerate(scores):
            face = Face(
                video_id=video.id,
                frame_id=frame.id,
                det_index=index,
                bbox=[0.0, 0.0, 1.0, 1.0],
                det_score=score,
                crop_sha=f"{sha_prefix}-{index}",
                quality_flags=0,
                aligned=True,
            )
            session.add(face)
            session.flush()
            faces.append((face.id, face.crop_sha, score))
        session.commit()
        return faces


def test_face_debug_filters_active_faces_and_sorts_by_confidence(monkeypatch, tmp_path):
    client, engine = _client(monkeypatch, tmp_path)
    try:
        active = _seed_faces(engine, [0.70, 0.50, 0.60], sha_prefix="active")
        _seed_faces(engine, [0.55], deleted=True, sha_prefix="deleted")

        response = client.get(
            "/api/faces/debug",
            params={"min_confidence": 0.50, "max_confidence": 0.60},
        )

        assert response.status_code == 200
        data = response.json()["data"]
        expected = sorted(
            [
                {"id": face_id, "crop_sha": crop_sha, "det_score": score}
                for face_id, crop_sha, score in active
                if 0.50 <= score <= 0.60
            ],
            key=lambda face: (face["det_score"], face["id"]),
        )
        assert data == {"items": expected, "next_cursor": None}
    finally:
        get_engine.cache_clear()


def test_face_debug_honors_exclusive_range_edges(monkeypatch, tmp_path):
    client, engine = _client(monkeypatch, tmp_path)
    try:
        faces = _seed_faces(engine, [0.50, 0.60, 0.70], sha_prefix="edges")

        response = client.get(
            "/api/faces/debug",
            params={
                "min_confidence": 0.50,
                "max_confidence": 0.70,
                "min_exclusive": "true",
                "max_exclusive": "true",
            },
        )

        assert response.status_code == 200
        assert response.json()["data"]["items"] == [
            {"id": faces[1][0], "crop_sha": "edges-1", "det_score": 0.60}
        ]
    finally:
        get_engine.cache_clear()


def test_face_debug_rejects_an_inverted_range(monkeypatch, tmp_path):
    client, _engine = _client(monkeypatch, tmp_path)
    try:
        response = client.get(
            "/api/faces/debug",
            params={"min_confidence": 0.80, "max_confidence": 0.70},
        )

        assert response.status_code == 400
        assert response.json() == {
            "ok": False,
            "error": {
                "code": "invalid_range",
                "message": "minimum confidence cannot exceed maximum confidence",
            },
        }
    finally:
        get_engine.cache_clear()


def test_face_debug_cursor_pages_equal_scores_without_overlap(monkeypatch, tmp_path):
    client, engine = _client(monkeypatch, tmp_path)
    try:
        seeded = _seed_faces(engine, [0.75] * 52, sha_prefix="page")

        first = client.get(
            "/api/faces/debug",
            params={"min_confidence": 0.75, "max_confidence": 0.75},
        ).json()["data"]
        second = client.get(
            "/api/faces/debug",
            params={
                "min_confidence": 0.75,
                "max_confidence": 0.75,
                "cursor": first["next_cursor"],
            },
        ).json()["data"]

        returned_ids = [item["id"] for item in first["items"] + second["items"]]
        assert returned_ids == [face_id for face_id, _sha, _score in seeded]
        assert len(first["items"]) == 50
        assert len(second["items"]) == 2
        assert second["next_cursor"] is None
    finally:
        get_engine.cache_clear()
