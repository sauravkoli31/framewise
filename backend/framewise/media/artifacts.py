import hashlib
from pathlib import Path

from framewise.contracts.paths import ArtifactKind, artifact_path


def save_image_bytes(data_dir: Path, kind: ArtifactKind, raw: bytes) -> str:
    """Content-address `raw` by sha256, write it under data_dir/<kind>/<sha>.jpg
    (idempotent), and return the sha. The dir is created if missing."""
    sha = hashlib.sha256(raw).hexdigest()
    dest = artifact_path(data_dir, kind, sha)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        tmp = dest.with_suffix(".jpg.tmp")
        tmp.write_bytes(raw)
        tmp.replace(dest)          # atomic
    return sha
