from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.identity import path_signature
from framewise.contracts.enums import VideoStatus
from framewise.db.models import Video


def _mtime_matches(dt: datetime | None, mtime: float) -> bool:
    """Return True when *dt* (from the DB) matches the filesystem mtime.

    Handles both tz-aware datetimes (as written by PROBE / upsert_video) and
    naive datetimes (legacy rows or SQLite round-trip stripping tzinfo).
    Tolerates ±2 s to cover SMB/NAS mtime precision and tz round-trip noise.
    """
    if dt is None:
        return False
    if dt.tzinfo is not None:
        ts = dt.timestamp()
    else:
        # Treat naive datetime as UTC (consistent with how we write it)
        ts = dt.replace(tzinfo=timezone.utc).timestamp()
    return abs(ts - mtime) < 2


def upsert_video(session: Session, source_id: int, path: Path) -> tuple[Video, bool]:
    """Path-based upsert: reads ZERO file bytes (only path.stat()).

    Returns (video, needs_processing) where needs_processing=True means the
    video is new or its mtime changed and it should be re-enqueued for PROBE
    and HASH_VIDEO. needs_processing=False means the video is unchanged —
    same row/id, status untouched, real content_hash preserved.

    OSError from stat() propagates: a vanished file mid-scan should fail the
    job rather than be silently ignored.
    """
    st = path.stat()  # let OSError propagate — vanished file = job failure

    # `.first()` (not `.scalar()`) so a pre-existing duplicate abs_path can never
    # hard-fail a scan with MultipleResultsFound; lowest id wins deterministically.
    cur = session.scalars(
        select(Video).where(Video.abs_path == str(path)).order_by(Video.id)
    ).first()
    if cur is not None:
        changed = not _mtime_matches(cur.fs_modified, st.st_mtime)
        cur.deleted = False
        cur.filename = path.name
        if changed:
            cur.size = st.st_size
            cur.fs_modified = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
            cur.status = VideoStatus.PENDING.value
            # content_hash left as-is; HASH_VIDEO will recompute it
            return cur, True
        # mtime unchanged — untouched; real content_hash preserved
        return cur, False

    # New path: create row with path_signature as placeholder hash
    v = Video(
        source_id=source_id,
        abs_path=str(path),
        filename=path.name,
        status=VideoStatus.PENDING.value,
        size=st.st_size,
        fs_modified=datetime.fromtimestamp(st.st_mtime, tz=timezone.utc),
        content_hash=path_signature(path),
    )
    session.add(v)
    session.flush()
    return v, True


def tombstone_missing(session: Session, source_id: int,
                      seen_paths: set[str]) -> int:
    """Mark deleted=True for non-deleted videos of this source whose abs_path
    is NOT in seen_paths. Returns the number tombstoned."""
    rows = session.scalars(
        select(Video).where(Video.source_id == source_id, Video.deleted == False)  # noqa: E712
    ).all()
    n = 0
    for v in rows:
        if v.abs_path not in seen_paths:
            v.deleted = True
            n += 1
    session.flush()
    return n
