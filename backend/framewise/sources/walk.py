import os
from collections.abc import Iterator
from pathlib import Path

VIDEO_EXTENSIONS = {
    ".mp4", ".m4v", ".mkv", ".mov", ".webm", ".avi", ".wmv",
    ".flv", ".mpg", ".mpeg", ".ts", ".3gp",
}
_SKIP_DIRS = {
    "@eaDir", "#recycle", "$RECYCLE.BIN", "lost+found",
    ".Trash", ".Trashes", ".Spotlight-V100", ".fseventsd",
}


def discover_videos(root: Path) -> Iterator[Path]:
    """Yield video files under root, recursively, via os.scandir (one readdir per
    dir; DirEntry caches type so no extra stat per entry — far faster over network
    shares than Path.rglob). Hidden + known junk/system dirs are pruned; directory
    symlinks are not followed; unreadable dirs/entries are skipped (not fatal)."""
    stack = [str(root)]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.startswith(".") or entry.name in _SKIP_DIRS:
                                continue
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            if os.path.splitext(entry.name)[1].lower() in VIDEO_EXTENSIONS:
                                yield Path(entry.path)
                    except OSError:
                        continue
        except OSError:
            continue
