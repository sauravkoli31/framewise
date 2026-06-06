from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select, func, distinct

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok, error, encode_cursor, decode_cursor
from framewise.contracts.enums import CardStatus, VideoStatus
from framewise.db.models import Video, Face, Person, WatchHistory
from framewise.db.session import make_session_factory
from framewise.discovery.rows import same_folder, with_same_people

router = APIRouter()
PAGE = 60
_INT64_MAX = 2**63 - 1   # SQLite INTEGER is signed 64-bit; binding a larger int raises OverflowError


def _parse_ids(raw: str) -> list[int]:
    """Parse a comma-separated id list into clamped, deduped ints. Drops blanks,
    non-numeric tokens, and out-of-(signed-64)-range values so they can never
    reach the SQLite bind layer (which would 500). Order-preserving + deduped."""
    out: list[int] = []
    for tok in raw.split(","):
        tok = tok.strip()
        if not tok:
            continue
        try:
            n = int(tok)
        except ValueError:
            continue
        if -_INT64_MAX - 1 <= n <= _INT64_MAX:
            out.append(n)
    return list(dict.fromkeys(out))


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
            responses={200: {"description": "Videos, optionally filtered by people or ids"},
                       422: {"description": "Request validation error"}})
def list_videos(people: str | None = None, match: str = "AND",
                ids: str | None = None, cursor: str | None = None):
    off = _safe_decode_cursor(cursor)
    with make_session_factory(get_engine())() as s:
        stmt = select(Video).where(Video.deleted == False)  # noqa: E712
        if ids is not None:
            # batch fetch by id (e.g. a detail page's same_folder/similar lists) —
            # an explicit empty/all-invalid set correctly yields no rows.
            stmt = stmt.where(Video.id.in_(_parse_ids(ids)))
        if people:
            pids = _parse_ids(people)   # dedupe so AND's len(pids) matches DISTINCT count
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


@router.get("/videos/{video_id}", responses={404: {"description": "Video not found"}})
def video_detail(video_id: int):
    with make_session_factory(get_engine())() as s:
        try:
            v = s.get(Video, video_id)
        except (OverflowError, ValueError):
            v = None
        if v is None or v.deleted:
            return JSONResponse(error("not_found", "video not found"), status_code=404)
        people = s.execute(
            select(Person.id, Person.name, Person.cover_face_id)
            .join(Face, Face.person_id == Person.id)
            .where(Face.video_id == video_id, Face.ignored == False)  # noqa: E712
            .group_by(Person.id)).all()
        cover_ids = [cover for _, _, cover in people if cover is not None]
        crops: dict[int, str] = {}
        if cover_ids:
            crops = {fid: sha for fid, sha in s.execute(
                select(Face.id, Face.crop_sha).where(Face.id.in_(cover_ids))).all()}
        wh = s.scalar(select(WatchHistory).where(WatchHistory.video_id == video_id))
        playable = bool(v.playable)
        data = {
            "id": v.id, "filename": v.filename, "duration": v.duration,
            "width": v.width, "height": v.height, "fps": v.fps,
            "container": v.container, "video_codec": v.video_codec, "audio_codec": v.audio_codec,
            "size": v.size, "thumb_sha": v.thumbnail_sha, "playable": playable,
            "status": v.status,
            "people": [{"id": pid, "name": name, "cover_face_id": cover,
                        "cover_crop_sha": (crops.get(cover) if cover is not None else None)}
                       for pid, name, cover in people],
            "same_folder": [x.id for x in same_folder(s, video_id)],
            "similar": [x.id for x in with_same_people(s, video_id)],
            "watch_position_s": (wh.position_s if wh else None),
        }
    return ok(data)
