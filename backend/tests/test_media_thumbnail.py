from framewise.media.thumbnail import make_thumbnail
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.contracts.paths import is_valid_sha


def test_make_thumbnail_produces_a_jpeg_artifact(video_clip, data_dir):
    clip = video_clip("thumb.mp4", seconds=2)
    sha = make_thumbnail(clip, ts=1.0, data_dir=data_dir)
    assert is_valid_sha(sha)
    dest = artifact_path(data_dir, ArtifactKind.THUMB, sha)
    assert dest.exists()
    # JPEG magic bytes
    assert dest.read_bytes()[:2] == b"\xff\xd8"
