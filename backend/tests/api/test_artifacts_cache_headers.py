"""Task 21 — artifact responses carry `Cache-Control: private, no-store`.

Reference photos are biometric data; the browser must not cache artifact bytes
on disk. The header applies to every artifact kind served by the stream router.
"""
from framewise.contracts.paths import ArtifactKind, artifact_path

from ._helpers import make_client


def _clear():
    from framewise.api.deps import get_engine
    get_engine.cache_clear()


def test_artifact_has_no_store_header(monkeypatch, tmp_path):
    client, _ = make_client(monkeypatch, tmp_path)
    data_dir = tmp_path / "data"
    try:
        sha = "ab" * 32
        p = artifact_path(data_dir, ArtifactKind.CROP, sha)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\xff\xd8artifact")

        r = client.get(f"/api/artifacts/{ArtifactKind.CROP.value}/{sha}")
        assert r.status_code == 200, r.text
        assert r.headers.get("cache-control") == "private, no-store"
    finally:
        _clear()


def test_reference_artifact_has_no_store_header(monkeypatch, tmp_path):
    client, _ = make_client(monkeypatch, tmp_path)
    data_dir = tmp_path / "data"
    try:
        sha = "cd" * 32
        p = artifact_path(data_dir, ArtifactKind.REFERENCE, sha)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\xff\xd8ref")

        r = client.get(f"/api/artifacts/{ArtifactKind.REFERENCE.value}/{sha}")
        assert r.status_code == 200, r.text
        assert r.headers.get("cache-control") == "private, no-store"
    finally:
        _clear()
