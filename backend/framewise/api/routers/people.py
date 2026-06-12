from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse
from sqlalchemy import select, func

from framewise.api.deps import get_engine
from framewise.contracts.envelope import error, ok
from framewise.db.models import Person, Face
from framewise.db.session import make_session_factory
from framewise.faces.identity import confirmed_person_ids_subq

router = APIRouter()


@router.get("/people",
            responses={200: {"description": "Confirmed people with non-ignored faces, by face count"}})
def list_people():
    # Only USER-CONFIRMED people (named/merged) are listed — provisional persons
    # auto-created by clustering are internal plumbing and stay hidden. Face count
    # still includes every non-ignored face (locked + later auto-assigned ones).
    with make_session_factory(get_engine())() as s:
        rows = s.execute(
            select(Person.id, Person.name, Person.cover_face_id, func.count(Face.id),
                   func.count(func.distinct(Face.video_id)))
            .join(Face, Face.person_id == Person.id)
            .where(Face.ignored == False,  # noqa: E712
                   Person.id.in_(confirmed_person_ids_subq()))
            .group_by(Person.id).order_by(func.count(Face.id).desc())
        ).all()
        cover_ids = [cover for _, _, cover, _, _ in rows if cover is not None]
        crops: dict[int, str] = {}
        if cover_ids:
            crops = {fid: sha for fid, sha in s.execute(
                select(Face.id, Face.crop_sha).where(Face.id.in_(cover_ids))).all()}
        # video_count = distinct videos the person appears in (shown on the card
        # instead of the raw face/image count); face_count kept for compatibility.
        items = [{"id": pid, "name": name, "cover_face_id": cover,
                  "cover_crop_sha": crops.get(cover) if cover is not None else None,
                  "face_count": n, "video_count": vcount}
                 for pid, name, cover, n, vcount in rows]
    return ok({"items": items})


@router.post("/people/{person_id}/rename",
             responses={200: {"description": "Renamed"},
                        400: {"description": "Blank name"},
                        404: {"description": "Person not found"}})
def rename_person(person_id: int, name: str = Body(..., embed=True)):
    cleaned = name.strip()
    if not cleaned:
        return JSONResponse(error("blank_name", "name cannot be blank"), status_code=400)
    with make_session_factory(get_engine())() as s:
        try:
            p = s.get(Person, person_id)
        except (OverflowError, ValueError):
            p = None
        if p is None:
            return JSONResponse(error("not_found", "person not found"), status_code=404)
        p.name = cleaned
        s.commit()
        return ok({"id": p.id, "name": p.name})
