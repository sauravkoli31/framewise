import os
"""confirmed_person_ids_subq widening for reference-only persons.

FIX 3b: a person created from a reference photo with NO selected clusters has
zero locked faces. The widened `confirmed_person_ids_subq` must still treat them
as confirmed via their attached, ready PersonReference — otherwise they are
orphaned (excluded from /people and from the suggestion pool).

Pins a fresh per-test legacy database (the dev .env points at an un-migrated Postgres).
"""
from sqlalchemy import select

from framewise.db.models import (
    Base, DetectionFrame, Face, Person, PersonReference, Source, Video,
)
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.identity import confirmed_person_ids_subq


def _engine(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _scaffold(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a")
    s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a" * 64)
    s.add(fr); s.flush()
    return v, fr


def test_ready_reference_only_person_is_confirmed(tmp_path):
    """A person with a ready attached reference but ZERO locked faces is confirmed."""
    Session = _engine(tmp_path)
    with Session() as s:
        p = Person(name="RefOnly"); s.add(p); s.flush()
        s.add(PersonReference(person_id=p.id, status="ready",
                              crop_sha="c" * 64, image_sha="i" * 64))
        s.commit()
        confirmed = set(s.scalars(confirmed_person_ids_subq()).all())
        assert p.id in confirmed


def test_locked_face_person_still_confirmed(tmp_path):
    """The original signal (>=1 locked non-ignored face) still confirms a person."""
    Session = _engine(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        p = Person(name="Faced"); s.add(p); s.flush()
        s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                   det_score=0.9, crop_sha="f" * 64, quality_flags=0, aligned=True,
                   person_id=p.id, locked=True))
        s.commit()
        confirmed = set(s.scalars(confirmed_person_ids_subq()).all())
        assert p.id in confirmed


def test_pending_reference_only_person_not_confirmed(tmp_path):
    """A non-ready reference does NOT confirm a person (no locked faces either)."""
    Session = _engine(tmp_path)
    with Session() as s:
        p = Person(name="Pending"); s.add(p); s.flush()
        s.add(PersonReference(person_id=p.id, status="pending",
                              crop_sha="c" * 64, image_sha="i" * 64))
        s.commit()
        confirmed = set(s.scalars(confirmed_person_ids_subq()).all())
        assert p.id not in confirmed


def test_unattached_ready_reference_does_not_confirm(tmp_path):
    """A ready reference with person_id=None confirms nobody."""
    Session = _engine(tmp_path)
    with Session() as s:
        p = Person(name="Unattached"); s.add(p); s.flush()
        s.add(PersonReference(person_id=None, status="ready",
                              crop_sha="c" * 64, image_sha="i" * 64))
        s.commit()
        confirmed = set(s.scalars(confirmed_person_ids_subq()).all())
        assert p.id not in confirmed
        assert None not in confirmed


def test_subquery_usable_as_in_operand(tmp_path):
    """The widened compound select still works as a `.in_(...)` scalar operand."""
    Session = _engine(tmp_path)
    with Session() as s:
        p = Person(name="RefOnly"); s.add(p); s.flush()
        s.add(PersonReference(person_id=p.id, status="ready",
                              crop_sha="c" * 64, image_sha="i" * 64))
        s.commit()
        ids = set(s.scalars(
            select(Person.id).where(Person.id.in_(confirmed_person_ids_subq()))
        ).all())
        assert ids == {p.id}
