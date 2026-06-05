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
