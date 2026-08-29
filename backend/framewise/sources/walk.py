import os
import queue
import threading
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

VIDEO_EXTENSIONS = {
    ".mp4", ".m4v", ".mkv", ".mov", ".webm", ".avi", ".wmv",
    ".flv", ".mpg", ".mpeg", ".ts", ".3gp",
}
_SKIP_DIRS = {
    "@eaDir", "#recycle", "$RECYCLE.BIN", "lost+found",
    ".Trash", ".Trashes", ".Spotlight-V100", ".fseventsd",
}


@dataclass(frozen=True)
class DiscoveredVideo:
    """A matching path plus metadata cached by its ``DirEntry``."""

    path: Path
    stat: os.stat_result


class WalkErrors(list[str]):
    """Thread-safe bounded error collection for a potentially huge SMB walk."""

    def __init__(self, max_items: int = 100):
        super().__init__()
        self.max_items = max_items
        self.total = 0
        self.dropped = 0
        self._lock = threading.Lock()

    def record(self, message: str) -> None:
        with self._lock:
            self.total += 1
            if len(self) < self.max_items:
                self.append(message)
            else:
                self.dropped += 1


def discover_video_entries(
    root: Path | str,
    errors: list[str] | None = None,
    *,
    workers: int = 8,
) -> Iterator[DiscoveredVideo]:
    """Yield matching files and cached metadata using bounded parallel traversal.

    Directory enumeration runs on a small worker pool because ``scandir`` and
    ``DirEntry.stat`` release the GIL while waiting on the filesystem. Results
    cross a bounded queue; callers (including the database writer) remain
    single-threaded. Directory symlinks are never followed.
    """
    if not 1 <= workers <= 64:
        raise ValueError("workers must be between 1 and 64")

    root_path = Path(root)
    directories: deque[Path] = deque([root_path])
    results: queue.Queue[DiscoveredVideo] = queue.Queue(maxsize=max(64, workers * 64))
    condition = threading.Condition()
    error_lock = threading.Lock()
    stop = threading.Event()
    active = 0
    finished = False
    soft_queue_limit = max(256, workers * 256)

    def record_error(path: str | Path, exc: OSError) -> None:
        if errors is None:
            return
        message = f"{path}: {exc}"
        if isinstance(errors, WalkErrors):
            errors.record(message)
            return
        with error_lock:
            errors.append(message)

    def emit(record: DiscoveredVideo) -> bool:
        while not stop.is_set():
            try:
                results.put(record, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    def process_directory(path: Path, fallback: list[Path]) -> None:
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    if stop.is_set():
                        return
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.startswith(".") or entry.name in _SKIP_DIRS:
                                continue
                            child = Path(entry.path)
                            with condition:
                                if len(directories) < soft_queue_limit:
                                    directories.append(child)
                                    condition.notify()
                                else:
                                    fallback.append(child)
                            continue
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        if os.path.splitext(entry.name)[1].lower() not in VIDEO_EXTENSIONS:
                            continue
                        entry_path = Path(entry.path)
                        try:
                            stat_result = entry.stat(follow_symlinks=False)
                        except OSError as exc:
                            record_error(entry_path, exc)
                            continue
                        if not emit(DiscoveredVideo(entry_path, stat_result)):
                            return
                    except OSError as exc:
                        record_error(entry.path, exc)
        except OSError as exc:
            record_error(path, exc)

    def worker() -> None:
        nonlocal active, finished
        fallback: list[Path] = []
        while not stop.is_set():
            if fallback:
                path = fallback.pop()
            else:
                with condition:
                    while not directories and not finished and not stop.is_set():
                        if active == 0:
                            finished = True
                            condition.notify_all()
                            break
                        condition.wait()
                    if finished or stop.is_set():
                        return
                    path = directories.popleft()
                    active += 1

            process_directory(path, fallback)

            if not fallback:
                with condition:
                    active -= 1
                    if not directories and active == 0:
                        finished = True
                    condition.notify_all()

    threads = [threading.Thread(target=worker, name=f"source-scan-{index}", daemon=True)
               for index in range(workers)]
    for thread in threads:
        thread.start()
    try:
        while True:
            try:
                yield results.get(timeout=0.05)
            except queue.Empty:
                with condition:
                    done = finished
                if done and results.empty():
                    break
    finally:
        stop.set()
        with condition:
            finished = True
            condition.notify_all()
        for thread in threads:
            thread.join(timeout=2)


def discover_videos(
    root: Path,
    errors: list[str] | None = None,
    *,
    workers: int = 1,
) -> Iterator[Path]:
    """Compatibility path-only view over the optimized metadata walker."""
    for discovered in discover_video_entries(root, errors, workers=workers):
        yield discovered.path
