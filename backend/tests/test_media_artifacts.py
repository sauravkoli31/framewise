import hashlib
from framewise.media.artifacts import save_image_bytes
from framewise.contracts.paths import ArtifactKind, artifact_path


def test_saves_content_addressed_and_is_idempotent(data_dir):
    raw = b"\xff\xd8\xff fake-jpeg-bytes"
    sha = save_image_bytes(data_dir, ArtifactKind.THUMB, raw)
    assert sha == hashlib.sha256(raw).hexdigest()
    dest = artifact_path(data_dir, ArtifactKind.THUMB, sha)
    assert dest.exists() and dest.read_bytes() == raw
    # second save is a no-op write but returns the same sha
    assert save_image_bytes(data_dir, ArtifactKind.THUMB, raw) == sha
