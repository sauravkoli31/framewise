from fastapi import APIRouter, Query
from sqlalchemy import select, func, distinct

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok, encode_cursor, decode_cursor
from framewise.contracts.enums import CardStatus, VideoStatus
from framewise.db.models import Video, Face
from framewise.db.session import make_session_factory

router = APIRouter()
PAGE = 60


def _safe_decode_cursor(cursor: str | None) -> int:
    """Decode a pagination cursor, returning 0 on any invalid input."""
    if cursor is None:
        return 0
    try:
        result = decode_cursor(cursor)
        return result if result is not None else 0
    except Exception:
        return 0


@router.get("/videos",
            responses={200: {"description": "Videos, optionally filtered by people"},
                       422: {"description": "Request validation error"}})
def list_videos(people: str | None = None, match: str = "AND",
                cursor: str | None = None):
    off = _safe_decode_cursor(cursor)
    with make_session_factory(get_engine())() as s:
        stmt = select(Video).where(Video.deleted == False)  # noqa: E712
        if people:
            try:
                pids = [int(x) for x in people.split(",") if x.strip()]
            except (ValueError, OverflowError):
                pids = []
            pids = list(dict.fromkeys(pids))   # dedupe so AND's len(pids) matches DISTINCT count
            if pids:
                sub = (select(Face.video_id)
                       .where(Face.person_id.in_(pids), Face.ignored == False)  # noqa: E712
                       .group_by(Face.video_id))
                if match.upper() == "AND":
                    sub = sub.having(func.count(distinct(Face.person_id)) == len(pids))
                stmt = stmt.where(Video.id.in_(sub))
        rows = s.scalars(stmt.order_by(Video.id).offset(off).limit(PAGE + 1)).all()
        items = []
        for v in rows[:PAGE]:
            playable = bool(v.playable)
            try:
                vs = VideoStatus(v.status)
                cs = CardStatus.from_video(vs)
                if vs == VideoStatus.READY and not playable:
                    cs = CardStatus.PREVIEW_ONLY
                status = cs.value
            except ValueError:
                status = CardStatus.PROBING.value
            items.append({"id": v.id, "filename": v.filename, "thumb_sha": v.thumbnail_sha,
                          "status": status, "playable": playable, "duration": v.duration})
        nxt = encode_cursor(off + PAGE) if len(rows) > PAGE else None
    return ok({"items": items, "next_cursor": nxt})
