"""On-demand storage and database metrics for the System settings page."""

import os
from pathlib import Path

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
    try:
        roots = list(os.scandir(data_dir))
    except OSError:
        return categories

    for entry in roots:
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
