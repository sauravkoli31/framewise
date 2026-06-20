import re
from enum import Enum
from pathlib import Path

_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
# content_hash() is an xxh64 hexdigest: exactly 16 lowercase hex chars — NOT a
# 64-char SHA-256 like artifact shas. Keep its own validator so preview_path
# accepts real hashes while still rejecting path-traversal input.
_CONTENT_HASH_RE = re.compile(r"^[0-9a-f]{16}$")


class ArtifactKind(str, Enum):
    THUMB = "thumbnails"
    CROP = "crops"
    PREVIEW = "preview_frames"
    DETECTION = "detection_frames"
    HERO = "hero_crops"
    REFERENCE = "reference"


def is_valid_sha(name: str) -> bool:
    return bool(_SHA_RE.match(name))


def is_valid_content_hash(name: str) -> bool:
    return bool(_CONTENT_HASH_RE.match(name))


def artifact_path(data_dir: Path, kind: ArtifactKind, sha: str) -> Path:
    if not is_valid_sha(sha):
        raise ValueError("invalid sha")
    return Path(data_dir) / kind.value / f"{sha}.jpg"


def preview_path(data_dir, content_hash: str) -> Path:
    """On-disk cache location for a video's hover-preview WebP, keyed by the
    video's content hash. Validates the hash (it names a file) to prevent path
    traversal."""
    if not is_valid_content_hash(content_hash):
        raise ValueError("invalid content hash")
    return Path(data_dir) / "previews" / f"{content_hash}.webp"
