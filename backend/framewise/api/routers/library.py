"""Library aggregates + continue-watching — small read-only endpoints that feed
the faces-forward signature. ORM-only (no ML imports) so the API boots ml-free."""
from fastapi import APIRouter
from sqlalchemy import select, func, distinct

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok
from framewise.contracts.enums import VideoStatus
from framewise.db.models import Video, Face, WatchHistory
from framewise.db.session import make_session_factory
from framewise.faces.identity import confirmed_person_ids_subq
from framewise.api.routers.videos import _people_for_videos

router = APIRouter()


@router.get("/library/stats")
def library_stats() -> dict:
    with make_session_factory(get_engine())() as s:
        videos = s.scalar(
            select(func.count(Video.id))
            .where(Video.deleted == False, Video.status == VideoStatus.READY.value))  # noqa: E712
        faces = s.scalar(select(func.count(Face.id)).where(Face.ignored == False))  # noqa: E712
        people = s.scalar(
            select(func.count(distinct(Face.person_id)))
            .where(Face.person_id.isnot(None), Face.ignored == False,  # noqa: E712
                   Face.person_id.in_(confirmed_person_ids_subq())))
    return ok({"videos": videos or 0, "faces": faces or 0, "people": people or 0})


@router.get("/library/continue")
def library_continue() -> dict:
    with make_session_factory(get_engine())() as s:
        v = s.execute(
            select(Video)
            .join(WatchHistory, WatchHistory.video_id == Video.id)
            .where(Video.deleted == False, WatchHistory.completed == False)  # noqa: E712
            .order_by(WatchHistory.watched_at.is_(None).asc(),
                      WatchHistory.watched_at.desc())
            .limit(1)).scalars().first()
        if v is None:
            return ok({"item": None})
        wh = s.scalar(select(WatchHistory).where(WatchHistory.video_id == v.id))
        people = _people_for_videos(s, [v.id]).get(v.id, [])
        item = {
            "id": v.id, "filename": v.filename, "thumb_sha": v.thumbnail_sha,
            "duration": v.duration, "position_s": (wh.position_s if wh else 0.0),
            "people": people,
        }
    return ok({"item": item})
