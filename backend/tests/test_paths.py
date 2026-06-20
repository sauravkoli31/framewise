import pytest
from framewise.contracts.paths import ArtifactKind, artifact_path, is_valid_sha


def test_artifact_path_is_content_addressed(tmp_path):
    sha = "a" * 64
    p = artifact_path(tmp_path, ArtifactKind.CROP, sha)
    assert p == tmp_path / "crops" / f"{sha}.jpg"


def test_invalid_sha_rejected(tmp_path):
    assert not is_valid_sha("../etc/passwd")
    assert not is_valid_sha("ZZZ")
    assert is_valid_sha("a" * 64)
    with pytest.raises(ValueError):
        artifact_path(tmp_path, ArtifactKind.THUMB, "../../evil")


def test_each_kind_has_its_own_dir(tmp_path):
    sha = "b" * 64
    assert artifact_path(tmp_path, ArtifactKind.THUMB, sha).parent.name == "thumbnails"
    assert artifact_path(tmp_path, ArtifactKind.DETECTION, sha).parent.name == "detection_frames"


def test_reference_artifact_kind_value():
    assert ArtifactKind.REFERENCE.value == "reference"


def test_reference_artifact_path(tmp_path):
    sha = "ab" * 32
    p = artifact_path(tmp_path, ArtifactKind.REFERENCE, sha)
    assert p == tmp_path / "reference" / f"{sha}.jpg"


def test_reference_artifact_path_invalid_sha(tmp_path):
    with pytest.raises(ValueError):
        artifact_path(tmp_path, ArtifactKind.REFERENCE, "bad")
