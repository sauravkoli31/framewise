from collections.abc import Iterator
from pathlib import Path

VIDEO_EXTENSIONS = {
    ".mp4", ".m4v", ".mkv", ".mov", ".webm", ".avi", ".wmv",
    ".flv", ".mpg", ".mpeg", ".ts", ".3gp",
}


def discover_videos(root: Path) -> Iterator[Path]:
    """Yield every video file under root (recursive), matched by extension
    case-insensitively. Symlinks are not followed (Path.rglob does not follow
    directory symlinks by default on CPython)."""
    for path in Path(root).rglob("*"):
        if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS:
            yield path
