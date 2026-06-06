from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.contracts.paths import ArtifactKind
from framewise.media.artifacts import save_image_bytes


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), tmp_path / "data"


def test_artifact_served_and_bad_sha_404(monkeypatch, tmp_path):
    client, data = _client(monkeypatch, tmp_path)
    try:
        sha = save_image_bytes(data, ArtifactKind.THUMB, b"\xff\xd8\xff jpegish")
        r = client.get(f"/api/artifacts/thumbnails/{sha}")
        assert r.status_code == 200 and r.content == b"\xff\xd8\xff jpegish"
        assert client.get("/api/artifacts/thumbnails/not-a-sha").status_code == 404
        assert client.get(f"/api/artifacts/boguskind/{sha}").status_code == 404
    finally:
        get_engine.cache_clear()


def test_artifact_valid_sha_but_absent_404(monkeypatch, tmp_path):
    client, data = _client(monkeypatch, tmp_path)
    try:
        absent = "a" * 64  # well-formed sha, but nothing written
        assert client.get(f"/api/artifacts/thumbnails/{absent}").status_code == 404
    finally:
        get_engine.cache_clear()
