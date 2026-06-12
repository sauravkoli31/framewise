import re
from enum import Enum
from pathlib import Path

_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class ArtifactKind(str, Enum):
    THUMB = "thumbnails"
    CROP = "crops"
    PREVIEW = "preview_frames"
    DETECTION = "detection_frames"
    HERO = "hero_crops"


def is_valid_sha(name: str) -> bool:
    return bool(_SHA_RE.match(name))


def artifact_path(data_dir: Path, kind: ArtifactKind, sha: str) -> Path:
    if not is_valid_sha(sha):
        raise ValueError("invalid sha")
    return Path(data_dir) / kind.value / f"{sha}.jpg"
