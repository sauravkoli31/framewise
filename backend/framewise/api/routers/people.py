from fastapi import APIRouter
from sqlalchemy import select, func

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok
from framewise.db.models import Person, Face
from framewise.db.session import make_session_factory

router = APIRouter()


@router.get("/people",
            responses={200: {"description": "People who have non-ignored faces, ordered by face count"}})
def list_people():
    with make_session_factory(get_engine())() as s:
        # only people who actually have (non-ignored) faces
        rows = s.execute(
            select(Person.id, Person.name, Person.cover_face_id, func.count(Face.id))
            .join(Face, Face.person_id == Person.id)
            .where(Face.ignored == False)  # noqa: E712
            .group_by(Person.id).order_by(func.count(Face.id).desc())
        ).all()
        items = [{"id": pid, "name": name, "cover_face_id": cover, "face_count": n}
                 for pid, name, cover, n in rows]
    return ok({"items": items})
