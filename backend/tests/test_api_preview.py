from pathlib import Path

from PIL import Image
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.contracts.paths import ArtifactKind, artifact_path, preview_path
from framewise.db.models import Base, Source, Video, PreviewFrame
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(data_dir))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng, data_dir


def _write_preview_frame(data_dir: Path, sha: str, color: str) -> None:
    """Write a real JPEG to the preview_frames artifact path so the endpoint can
    read it back during generation."""
    dest = artifact_path(data_dir, ArtifactKind.PREVIEW, sha)
    dest.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 180), color).save(dest, format="JPEG")


def _seed(eng, data_dir, *, with_frames=True) -> int:
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/v", content_hash="a" * 64,
                  filename="v.mp4", status="ready")
        s.add(v); s.flush()
        if with_frames:
            for i, (sha, color) in enumerate([("1" * 64, "red"), ("2" * 64, "green"),
                                              ("3" * 64, "blue")]):
                _write_preview_frame(data_dir, sha, color)
                s.add(PreviewFrame(video_id=v.id, ts_seconds=float(i), image_sha=sha))
        s.commit()
        return v.id


def test_preview_generates_and_caches(monkeypatch, tmp_path):
    client, eng, data_dir = _client(monkeypatch, tmp_path)
    vid = _seed(eng, data_dir)
    r = client.get(f"/api/videos/{vid}/preview")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/webp"
    assert r.content[:4] == b"RIFF" and r.content[8:12] == b"WEBP"
    cache = preview_path(data_dir, "a" * 64)
    assert cache.exists()
    mtime = cache.stat().st_mtime
    # second request is served from cache (no regeneration)
    r2 = client.get(f"/api/videos/{vid}/preview")
    assert r2.status_code == 200 and r2.content[:4] == b"RIFF"
    assert cache.stat().st_mtime == mtime
    assert r2.content == r.content


def test_preview_404_for_missing_video(monkeypatch, tmp_path):
    client, eng, data_dir = _client(monkeypatch, tmp_path)
    assert client.get("/api/videos/9999/preview").status_code == 404


def test_preview_404_when_no_frames_yet(monkeypatch, tmp_path):
    client, eng, data_dir = _client(monkeypatch, tmp_path)
    vid = _seed(eng, data_dir, with_frames=False)
    assert client.get(f"/api/videos/{vid}/preview").status_code == 404


def test_preview_404_for_deleted_video(monkeypatch, tmp_path):
    client, eng, data_dir = _client(monkeypatch, tmp_path)
    vid = _seed(eng, data_dir)
    with make_session_factory(eng)() as s:
        v = s.get(Video, vid); v.deleted = True; s.commit()
    assert client.get(f"/api/videos/{vid}/preview").status_code == 404


def test_preview_404_when_frame_files_missing(monkeypatch, tmp_path):
    client, eng, data_dir = _client(monkeypatch, tmp_path)
    # Seed PreviewFrame rows whose .jpg files were never written to disk.
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/v", content_hash="b" * 64,
                  filename="v.mp4", status="ready")
        s.add(v); s.flush()
        s.add(PreviewFrame(video_id=v.id, ts_seconds=0.0, image_sha="9" * 64))
        s.commit()
        vid = v.id
    r = client.get(f"/api/videos/{vid}/preview")
    assert r.status_code == 404
