from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.identity import content_hash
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
    """Insert a new pending Video for `path`, or — if a video with the same
    content hash already exists — update its abs_path/filename (handles moves)
    and un-tombstone it. Returns (video, created).

    Fast path: if a non-deleted Video already exists at *this exact path* with
    the same size and mtime, return it immediately without reading the file
    (avoids the full-file hash on every rescan — critical for SMB/NAS shares).
    """
    # --- cheap stat first ---------------------------------------------------
    try:
        st = path.stat()
    except OSError:
        st = None

    if st is not None:
        cur = session.scalar(select(Video).where(Video.abs_path == str(path)))
        if (cur is not None
                and not cur.deleted
                and cur.size == st.st_size
                and _mtime_matches(cur.fs_modified, st.st_mtime)):
            return cur, False  # unchanged at same path → skip the full-file hash

    # --- full-file hash (move detection + new files) ------------------------
    chash = content_hash(path)
    fs_mod = (datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
              if st is not None else None)

    existing = session.scalar(select(Video).where(Video.content_hash == chash))
    if existing is not None:
        existing.abs_path = str(path)
        existing.filename = path.name
        existing.deleted = False
        if st is not None:
            existing.size = st.st_size
            existing.fs_modified = fs_mod
        session.flush()
        return existing, False

    v = Video(
        source_id=source_id,
        abs_path=str(path),
        content_hash=chash,
        filename=path.name,
        status="pending",
        size=(st.st_size if st is not None else None),
        fs_modified=fs_mod,
    )
    session.add(v)
    session.flush()
    return v, True


def tombstone_missing(session: Session, source_id: int,
                      seen_hashes: set[str]) -> int:
    """Mark deleted=True for non-deleted videos of this source whose content
    hash was NOT seen in the latest walk. Returns the number tombstoned."""
    rows = session.scalars(
        select(Video).where(Video.source_id == source_id, Video.deleted == False)  # noqa: E712
    ).all()
    n = 0
    for v in rows:
        if v.content_hash not in seen_hashes:
            v.deleted = True
            n += 1
    session.flush()
    return n
