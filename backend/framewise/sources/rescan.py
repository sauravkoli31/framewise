from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from framewise.contracts.identity import content_hash
from framewise.db.models import Video


def upsert_video(session: Session, source_id: int, path: Path) -> tuple[Video, bool]:
    """Insert a new pending Video for `path`, or — if a video with the same
    content hash already exists — update its abs_path/filename (handles moves)
    and un-tombstone it. Returns (video, created)."""
    chash = content_hash(path)
    existing = session.scalar(select(Video).where(Video.content_hash == chash))
    if existing is not None:
        existing.abs_path = str(path)
        existing.filename = path.name
        existing.deleted = False
        session.flush()
        return existing, False
    v = Video(source_id=source_id, abs_path=str(path), content_hash=chash,
              filename=path.name, status="pending")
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
