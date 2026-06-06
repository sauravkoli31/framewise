import hashlib
from pathlib import Path
import xxhash

_CHUNK = 1024 * 1024


def content_hash(path: Path) -> str:
    h = xxhash.xxh64()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def quick_signature(path: Path) -> tuple[int, int]:
    st = path.stat()
    return (st.st_size, int(st.st_mtime))


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest (64 hex chars) of the file at *path*.

    Reads in chunks to avoid loading large files fully into memory.
    The result is a valid artifact SHA suitable for content-addressing
    (passes ``framewise.contracts.paths.is_valid_sha``).
    """
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()
