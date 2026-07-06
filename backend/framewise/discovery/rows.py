from datetime import datetime, timezone
from sqlalchemy import select, func, distinct
from sqlalchemy.orm import Session

from framewise.contracts.enums import VideoStatus
from framewise.db.models import Face, Video, WatchHistory

_READY = VideoStatus.READY.value


def _base(stmt):
    return stmt.where(Video.deleted == False, Video.status == _READY)  # noqa: E712


def recently_added(session: Session, limit: int = 24) -> list[Video]:
    return list(session.scalars(_base(select(Video)).order_by(Video.added_at.desc()).limit(limit)))


def unwatched(session: Session, limit: int = 24) -> list[Video]:
    watched = select(WatchHistory.video_id).where(WatchHistory.completed == True)  # noqa: E712
    return list(session.scalars(
        _base(select(Video)).where(Video.id.not_in(watched)).order_by(Video.added_at.desc()).limit(limit)))


def _on_this_day_stmt(dialect: str, d: datetime, limit: int):
    # Month-day extraction is dialect-specific: SQLAlchemy emits func.strftime
    # verbatim on every backend, and Postgres has no strftime (UndefinedFunction
    # → the whole feed 500s under FRAMEWISE_DATABASE_URL). Same dialect branch
    # as sources/service.py and faces/handlers.py.
    if dialect == "postgresql":
        mmdd = func.to_char(Video.fs_created, "MM-DD")
    else:
        mmdd = func.strftime("%m-%d", Video.fs_created)
    return (_base(select(Video))
            .where(Video.fs_created.is_not(None), mmdd == d.strftime("%m-%d"))
            .order_by(Video.fs_created.desc()).limit(limit))


def on_this_day(session: Session, limit: int = 24, today: datetime | None = None) -> list[Video]:
    d = today or datetime.now(timezone.utc)
    return list(session.scalars(_on_this_day_stmt(session.bind.dialect.name, d, limit)))


def same_folder(session: Session, video_id: int, limit: int = 24) -> list[Video]:
    v = session.get(Video, video_id)
    if v is None:
        return []
    return list(session.scalars(
        _base(select(Video)).where(Video.source_id == v.source_id, Video.id != video_id)
        .order_by(Video.added_at.desc()).limit(limit)))


def with_same_people(session: Session, video_id: int, limit: int = 24) -> list[Video]:
    pids = select(distinct(Face.person_id)).where(Face.video_id == video_id,
                                                  Face.person_id.is_not(None), Face.ignored == False)  # noqa: E712
    matches = (select(Face.video_id, func.count(distinct(Face.person_id)).label("shared"))
               .where(Face.person_id.in_(pids), Face.video_id != video_id, Face.ignored == False)  # noqa: E712
               .group_by(Face.video_id).subquery())
    return list(session.scalars(
        _base(select(Video)).join(matches, Video.id == matches.c.video_id)
        .order_by(matches.c.shared.desc()).limit(limit)))


def feed(session: Session) -> list[dict]:
    """Assemble the home feed from the no-anchor row builders. Empty rows are
    omitted (self-hiding). Each row: {key, title, videos:[Video]}."""
    builders = [
        ("recently_added", "Recently added", recently_added),
        ("on_this_day", "On this day", on_this_day),
        ("unwatched", "Unwatched", unwatched),
    ]
    rows = []
    for key, title, fn in builders:
        vids = fn(session)
        if vids:
            rows.append({"key": key, "title": title, "videos": vids})
    return rows
