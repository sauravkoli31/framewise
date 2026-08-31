import time

import pytest
from fastapi.testclient import TestClient

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import (
    Base,
    FaceCluster,
    Job,
    Person,
    PersonReference,
    Source,
    Video,
)
from framewise.db.session import make_session_factory
from framewise.system.storage import storage_categories


def _client(monkeypatch, tmp_path):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(data_dir))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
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
        data_dir,
    )


def test_storage_categories_rejects_an_unavailable_data_directory(tmp_path):
    """Catches a missing data root being misreported as a successful zero-byte scan."""
    with pytest.raises(FileNotFoundError):
        storage_categories(tmp_path / "missing")


def test_storage_endpoint_reports_managed_bytes_and_operational_counts(
    monkeypatch, tmp_path
):
    """Catches omitted storage roots, deleted-video leakage, and wrong status buckets."""
    client, engine, data_dir = _client(monkeypatch, tmp_path)
    files = {
        "thumbnails/a.jpg": b"thumb",
        "crops/b.jpg": b"face-crop",
        "preview_frames/c.jpg": b"preview-frame",
        "detection_frames/d.jpg": b"detection-frame",
        "previews/e.webp": b"hover-preview",
        "hero_crops/f.jpg": b"hero",
        "reference/g.jpg": b"reference-image",
        "pending_refs/1": b"pending-upload",
        "misc/unknown.bin": b"other",
    }
    for relative_path, content in files.items():
        path = data_dir / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    with make_session_factory(engine)() as session:
        source = Source(label="Media", root_path="/media", type="local", status="idle")
        session.add(source)
        session.flush()
        session.add_all(
            [
                Video(
                    source_id=source.id,
                    abs_path="/media/ready.mp4",
                    content_hash="a" * 16,
                    filename="ready.mp4",
                    status="ready",
                    size=1_000,
                ),
                Video(
                    source_id=source.id,
                    abs_path="/media/working.mp4",
                    content_hash="b" * 16,
                    filename="working.mp4",
                    status="detecting",
                    size=2_000,
                ),
                Video(
                    source_id=source.id,
                    abs_path="/media/failed.mp4",
                    content_hash="c" * 16,
                    filename="failed.mp4",
                    status="failed",
                    size=4_000,
                ),
                Video(
                    source_id=source.id,
                    abs_path="/media/deleted.mp4",
                    content_hash="d" * 16,
                    filename="deleted.mp4",
                    status="ready",
                    size=8_000,
                    deleted=True,
                ),
            ]
        )
        session.add_all([Person(name="Ada"), Person(name="Grace")])
        session.add(FaceCluster(status="unreviewed", size=3))
        session.add_all(
            [
                PersonReference(status="ready", image_sha="e" * 64),
                Job(type="probe", status="queued"),
                Job(type="detect_faces", status="running"),
                Job(type="thumbnail", status="failed"),
            ]
        )
        session.commit()

    started_at = time.monotonic()
    response = client.get("/api/system/storage")
    assert time.monotonic() - started_at < 0.9
    assert response.status_code == 200

    result = response.json()["data"]
    deadline = time.monotonic() + 5
    while result["status"] == "refreshing" and time.monotonic() < deadline:
        time.sleep(0.01)
        result = client.get("/api/system/storage").json()["data"]

    assert result["status"] == "ready"
    assert result["refreshed_at"] is not None
    data = result["snapshot"]
    categories = data["storage"]["categories"]
    assert categories == {
        "thumbnails": 5,
        "face_crops": 9,
        "preview_frames": 13,
        "detection_frames": 15,
        "preview_cache": 13,
        "hero_crops": 4,
        "reference_images": 15,
        "pending_uploads": 14,
        "other": 5,
    }
    assert data["storage"]["data_directory_bytes"] == 93
    assert data["storage"]["database_bytes"] > 0
    assert data["storage"]["total_bytes"] == 93 + data["storage"]["database_bytes"]
    assert data["library"] == {
        "videos": {
            "active": 3,
            "ready": 1,
            "processing": 1,
            "failed": 1,
            "deleted": 1,
            "source_bytes": 7_000,
        },
        "named_people": 2,
        "faces": 0,
        "unreviewed_groups": 1,
        "sources": 1,
        "reference_images": 1,
    }
    assert data["jobs"] == {"queued": 1, "running": 1, "failed": 1}
