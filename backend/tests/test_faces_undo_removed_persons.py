import os
# backend/tests/test_faces_undo_removed_persons.py
import json
import pytest
from datetime import datetime, timezone
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Person, ActionLog
from framewise.faces.review import undo, ReviewError


def _env(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_undo_recreates_removed_person(tmp_path):
    Session = _env(tmp_path)
    with Session() as s:
        p = Person(id=7, name="Person 7"); s.add(p); s.flush()
        ca = p.created_at.isoformat()
        snap = {"kind": "auto_merge", "faces": [], "clusters": [],
                "removed_persons": [{"id": 7, "name": "Person 7", "cover_face_id": None,
                                     "created_at": ca}],
                "token": "deadbeefdeadbeef"}
        s.add(ActionLog(kind="auto_merge", snapshot=json.dumps(snap)))
        s.delete(p); s.commit()
        undo(s, "deadbeefdeadbeef"); s.commit()
        back = s.get(Person, 7)
        assert back is not None and back.name == "Person 7"


def test_undo_refuses_when_id_reused_by_different_person(tmp_path):
    Session = _env(tmp_path)
    with Session() as s:
        snap = {"kind": "auto_merge", "faces": [], "clusters": [],
                "removed_persons": [{"id": 7, "name": "Old 7", "cover_face_id": None,
                                     "created_at": "2020-01-01T00:00:00+00:00"}],
                "token": "cafebabecafebabe"}
        s.add(ActionLog(kind="auto_merge", snapshot=json.dumps(snap)))
        # id 7 now belongs to a DIFFERENT, newer person (reused rowid)
        s.add(Person(id=7, name="New 7")); s.commit()
        with pytest.raises(ReviewError, match="undo_unsafe"):
            undo(s, "cafebabecafebabe")
