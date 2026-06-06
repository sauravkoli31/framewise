from fastapi import APIRouter

from framewise.api.deps import get_engine
from framewise.contracts.enums import CardStatus, VideoStatus
from framewise.contracts.envelope import ok
from framewise.db.session import make_session_factory
from framewise.discovery.rows import feed

router = APIRouter()


def _card(v) -> dict:
    playable = bool(v.playable)
    try:
        vs = VideoStatus(v.status)
        cs = CardStatus.PREVIEW_ONLY if (vs == VideoStatus.READY and not playable) else CardStatus.from_video(vs)
        status = cs.value
    except ValueError:
        status = CardStatus.PROBING.value
    return {"id": v.id, "filename": v.filename, "thumb_sha": v.thumbnail_sha,
            "status": status, "playable": playable, "duration": v.duration}


@router.get("/discovery/feed")
def discovery_feed():
    with make_session_factory(get_engine())() as s:
        rows = [{"key": r["key"], "title": r["title"], "videos": [_card(v) for v in r["videos"]]}
                for r in feed(s)]
    return ok({"rows": rows})
