import os
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Person, PersonReference


def _make_session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_person_reference_creates_with_defaults(tmp_path):
    Session = _make_session(tmp_path)
    with Session() as s:
        ref = PersonReference(status="pending")
        s.add(ref)
        s.commit()
    with Session() as s:
        row = s.scalar(select(PersonReference))
        assert row is not None
        assert row.status == "pending"
        assert row.person_id is None
        assert row.failure_reason is None
        assert row.embedding is None
        assert row.crop_sha is None
        assert row.image_sha is None
        assert row.det_score is None
        assert row.quality_flags is None
        assert row.faces_detected is None
        assert row.created_at is not None


def test_person_reference_with_person_id(tmp_path):
    Session = _make_session(tmp_path)
    with Session() as s:
        person = Person(name="Alice")
        s.add(person)
        s.flush()
        ref = PersonReference(person_id=person.id, status="ready",
                              image_sha="ab" * 32, crop_sha="cd" * 32,
                              det_score=0.95, quality_flags=0, faces_detected=1)
        s.add(ref)
        s.commit()
    with Session() as s:
        row = s.scalar(select(PersonReference).where(PersonReference.status == "ready"))
        assert row.person_id is not None
        assert row.image_sha == "ab" * 32
        assert row.crop_sha == "cd" * 32
        assert row.det_score == 0.95
        assert row.quality_flags == 0
        assert row.faces_detected == 1


def test_person_cover_crop_sha_defaults_none(tmp_path):
    Session = _make_session(tmp_path)
    with Session() as s:
        person = Person(name="Bob")
        s.add(person)
        s.commit()
    with Session() as s:
        p = s.scalar(select(Person).where(Person.name == "Bob"))
        assert p.cover_crop_sha is None


def test_person_cover_crop_sha_is_settable(tmp_path):
    Session = _make_session(tmp_path)
    with Session() as s:
        person = Person(name="Carol", cover_crop_sha="ef" * 32)
        s.add(person)
        s.commit()
    with Session() as s:
        p = s.scalar(select(Person).where(Person.name == "Carol"))
        assert p.cover_crop_sha == "ef" * 32
