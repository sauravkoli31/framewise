import hashlib
from concurrent.futures import ThreadPoolExecutor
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


def test_concurrent_saves_of_identical_content(data_dir):
    """Parallel frame extraction can save byte-identical frames (same sha) from
    many threads at once. Concurrent saves must not race on the temp file: all
    return the same sha, the file is correct, no exception, no leftover .tmp."""
    raw = b"\xff\xd8\xff black-frame" * 256
    with ThreadPoolExecutor(max_workers=16) as ex:
        shas = list(ex.map(
            lambda _: save_image_bytes(data_dir, ArtifactKind.DETECTION, raw),
            range(128)))
    assert len(set(shas)) == 1
    dest = artifact_path(data_dir, ArtifactKind.DETECTION, shas[0])
    assert dest.read_bytes() == raw
    assert not list(dest.parent.glob("*.tmp"))   # no orphaned temp files
