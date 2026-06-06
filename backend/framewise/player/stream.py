from pathlib import Path
from sqlalchemy.orm import Session

from framewise.contracts.pathsafety import PathSafetyError, resolve_under_roots
from framewise.db.models import Video


class StreamError(Exception):
    pass


def resolve_video_path(session: Session, video_id: int, roots: list[Path]) -> Path:
    """Resolve a video id to its on-disk path, confined to the allowlisted source
    roots (path-safety chokepoint). Raises StreamError on missing/tombstoned video
    or any path-safety violation (caller maps to 404)."""
    v = session.get(Video, video_id)
    if v is None or v.deleted:
        raise StreamError("video not found")
    try:
        return resolve_under_roots(v.abs_path, roots)
    except PathSafetyError as exc:
        raise StreamError(str(exc)) from exc
