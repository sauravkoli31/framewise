import hashlib
import os
import uuid
from pathlib import Path

from framewise.contracts.paths import ArtifactKind, artifact_path


def save_image_bytes(data_dir: Path, kind: ArtifactKind, raw: bytes) -> str:
    """Content-address `raw` by sha256, write it under data_dir/<kind>/<sha>.jpg
    (idempotent + concurrency-safe), and return the sha. The dir is created if
    missing."""
    sha = hashlib.sha256(raw).hexdigest()
    dest = artifact_path(data_dir, kind, sha)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        # Per-writer temp name. Parallel frame extraction can save byte-identical
        # frames (black/static scenes => same sha) from several threads at once;
        # a single shared <sha>.jpg.tmp would let one writer's atomic rename pull
        # the file out from under another's (FileNotFoundError). A unique temp +
        # atomic replace makes the last writer win with identical content.
        tmp = dest.parent / f"{dest.name}.{uuid.uuid4().hex}.tmp"
        try:
            tmp.write_bytes(raw)
            os.replace(tmp, dest)          # atomic
        finally:
            tmp.unlink(missing_ok=True)    # clean up if replace didn't consume it
    return sha
