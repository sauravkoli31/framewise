"""Storage and database metrics for the System settings page."""

import json
import os
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from framewise.contracts.enums import ClusterStatus, JobStatus, VideoStatus
from framewise.db.models import (
    Face,
    FaceCluster,
    Job,
    Person,
    PersonReference,
    Source,
    Video,
)


_STORAGE_ROOTS = {
    "thumbnails": "thumbnails",
    "crops": "face_crops",
    "preview_frames": "preview_frames",
    "detection_frames": "detection_frames",
    "previews": "preview_cache",
    "hero_crops": "hero_crops",
    "reference": "reference_images",
    "pending_refs": "pending_uploads",
}

_CACHE_FILENAME = ".storage-snapshot-v1.json"
_CACHE_VERSION = 1


class StorageSnapshotCache:
    """Persist and refresh an expensive storage snapshot off the request path."""

    def __init__(self, data_dir: Path, *, max_age_seconds: float = 3_600) -> None:
        self._cache_path = data_dir / _CACHE_FILENAME
        self._max_age_seconds = max_age_seconds
        self._lock = threading.Lock()
        self._loaded = False
        self._refreshing = False
        self._snapshot: dict[str, Any] | None = None
        self._refreshed_at: datetime | None = None

    def get(
        self,
        measure: Callable[[], dict[str, Any]],
        *,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Return current state immediately and schedule at most one refresh."""
        with self._lock:
            if not self._loaded:
                self._load()
                self._loaded = True

            stale = (
                self._refreshed_at is None
                or (datetime.now(timezone.utc) - self._refreshed_at).total_seconds()
                >= self._max_age_seconds
            )
            if (force_refresh or stale) and not self._refreshing:
                self._refreshing = True
                threading.Thread(
                    target=self._refresh,
                    args=(measure,),
                    name="storage-snapshot-refresh",
                    daemon=True,
                ).start()

            return {
                "status": "refreshing" if self._refreshing else "ready",
                "refreshed_at": (
                    self._refreshed_at.isoformat()
                    if self._refreshed_at is not None
                    else None
                ),
                "snapshot": self._snapshot,
            }

    def _load(self) -> None:
        try:
            payload = json.loads(self._cache_path.read_text(encoding="utf-8"))
            if payload.get("version") != _CACHE_VERSION:
                return
            refreshed_at = datetime.fromisoformat(payload["refreshed_at"])
            if refreshed_at.tzinfo is None:
                refreshed_at = refreshed_at.replace(tzinfo=timezone.utc)
            snapshot = payload["snapshot"]
            if not isinstance(snapshot, dict):
                return
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            return
        self._refreshed_at = refreshed_at
        self._snapshot = snapshot

    def _refresh(self, measure: Callable[[], dict[str, Any]]) -> None:
        try:
            snapshot = measure()
            refreshed_at = datetime.now(timezone.utc)
            self._persist(snapshot, refreshed_at)
        except Exception:  # noqa: BLE001 - a failed refresh must not kill request handling
            with self._lock:
                self._refreshing = False
            return

        with self._lock:
            self._snapshot = snapshot
            self._refreshed_at = refreshed_at
            self._refreshing = False

    def _persist(self, snapshot: dict[str, Any], refreshed_at: datetime) -> None:
        payload = {
            "version": _CACHE_VERSION,
            "refreshed_at": refreshed_at.isoformat(),
            "snapshot": snapshot,
        }
        temporary = self._cache_path.with_name(
            f"{_CACHE_FILENAME}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        try:
            temporary.write_text(json.dumps(payload), encoding="utf-8")
            os.replace(temporary, self._cache_path)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


_snapshot_caches: dict[Path, StorageSnapshotCache] = {}
_snapshot_caches_lock = threading.Lock()


def get_storage_snapshot_cache(data_dir: Path) -> StorageSnapshotCache:
    """Return the process cache associated with a resolved data directory."""
    key = data_dir.resolve()
    with _snapshot_caches_lock:
        cache = _snapshot_caches.get(key)
        if cache is None:
            cache = StorageSnapshotCache(key)
            _snapshot_caches[key] = cache
        return cache


def _tree_size(path: Path) -> int:
    """Return regular-file bytes below *path* without following symlinks."""
    total = 0
    pending = [path]
    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def storage_categories(data_dir: Path) -> dict[str, int]:
    """Measure known managed roots and group every unknown root under ``other``."""
    categories = {category: 0 for category in _STORAGE_ROOTS.values()}
    categories["other"] = 0
    with os.scandir(data_dir) as entries:
        roots = list(entries)

    for entry in roots:
        if entry.name == _CACHE_FILENAME or entry.name.startswith(
            f"{_CACHE_FILENAME}."
        ):
            continue
        if entry.is_symlink():
            continue
        category = _STORAGE_ROOTS.get(entry.name, "other")
        try:
            if entry.is_dir(follow_symlinks=False):
                categories[category] += _tree_size(Path(entry.path))
            elif entry.is_file(follow_symlinks=False):
                categories[category] += entry.stat(follow_symlinks=False).st_size
        except OSError:
            continue
    return categories


def _count(session: Session, model, *criteria) -> int:
    return int(session.scalar(select(func.count(model.id)).where(*criteria)) or 0)


def storage_snapshot(session: Session, data_dir: Path) -> dict:
    categories = storage_categories(data_dir)
    data_directory_bytes = sum(categories.values())
    database_bytes = int(
        session.scalar(select(func.pg_database_size(func.current_database()))) or 0
    )

    active_video = Video.deleted.is_(False)
    source_bytes = int(
        session.scalar(
            select(func.coalesce(func.sum(Video.size), 0)).where(active_video)
        )
        or 0
    )

    return {
        "storage": {
            "total_bytes": data_directory_bytes + database_bytes,
            "data_directory_bytes": data_directory_bytes,
            "database_bytes": database_bytes,
            "categories": categories,
        },
        "library": {
            "videos": {
                "active": _count(session, Video, active_video),
                "ready": _count(
                    session, Video, active_video, Video.status == VideoStatus.READY.value
                ),
                "processing": _count(
                    session,
                    Video,
                    active_video,
                    Video.status.notin_(
                        [VideoStatus.READY.value, VideoStatus.FAILED.value]
                    ),
                ),
                "failed": _count(
                    session, Video, active_video, Video.status == VideoStatus.FAILED.value
                ),
                "deleted": _count(session, Video, Video.deleted.is_(True)),
                "source_bytes": source_bytes,
            },
            "named_people": _count(session, Person),
            "faces": _count(session, Face, Face.ignored.is_(False)),
            "unreviewed_groups": _count(
                session,
                FaceCluster,
                FaceCluster.status == ClusterStatus.UNREVIEWED.value,
            ),
            "sources": _count(session, Source),
            "reference_images": _count(
                session, PersonReference, PersonReference.image_sha.isnot(None)
            ),
        },
        "jobs": {
            "queued": _count(session, Job, Job.status == JobStatus.QUEUED.value),
            "running": _count(session, Job, Job.status == JobStatus.RUNNING.value),
            "failed": _count(session, Job, Job.status == JobStatus.FAILED.value),
        },
    }
