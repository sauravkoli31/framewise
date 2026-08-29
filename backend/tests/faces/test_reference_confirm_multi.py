import os
"""BE-6: multi-reference confirm — array attach + array-aware undo.

Contract:
  create_person_from_reference(s, name, reference_ids=[r1,r2], cluster_ids=[], versions=[],
                               set_cover=True)
      -> both r1.person_id == r2.person_id == person.id
      -> person.cover_crop_sha == r1.crop_sha  (first ready ref)

  undo(s, token)
      -> r1.person_id is None AND r2.person_id is None
      -> person row deleted with NO FK violation (foreign_keys=ON)

attach_reference(s, person_id, reference_ids=[r1,r2], cluster_ids=[], versions=[],
                 set_cover=True)
      -> both refs attached, cover from r1
      -> undo detaches both (person kept)

Legacy back-compat: callers that still pass reference_id (singular) must still work.

DB is pinned to per-test SQLite with foreign_keys=ON.
"""
import pytest
from sqlalchemy import event, text

from framewise.contracts.embeddings import l2_normalize, pack_embedding
from framewise.db.models import Base, Person, PersonReference, Source, Video, DetectionFrame
from framewise.db.session import make_engine, make_session_factory
from framewise.faces import review as rv

import numpy as np


def _vec(axis: int) -> np.ndarray:
    v = np.zeros(512, dtype=np.float32)
    v[axis] = 1.0
    return l2_normalize(v)


def _make_session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])

    # Enable FK enforcement so undo detach-before-delete is verified
    @event.listens_for(eng, "connect")
    def set_fk(conn, rec):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def _mk_ref(s, crop_sha, axis=0):
    ref = PersonReference(
        status="ready",
        crop_sha=crop_sha,
        image_sha=crop_sha,
        embedding=pack_embedding(_vec(axis)),
    )
    s.add(ref)
    s.flush()
    return ref


# ---------------------------------------------------------------------------
# create_person_from_reference — array form
# ---------------------------------------------------------------------------

def test_create_person_from_multiple_references(tmp_path):
    """Both refs become attached; cover comes from the first ready ref."""
    eng, Session = _make_session(tmp_path)
    with Session() as s:
        r1 = _mk_ref(s, "a" * 64, axis=0)
        r2 = _mk_ref(s, "b" * 64, axis=1)
        r1_id, r2_id = r1.id, r2.id
        r1_crop = r1.crop_sha
        s.commit()

    with Session() as s:
        result = rv.create_person_from_reference(
            s, name="Multi", reference_ids=[r1_id, r2_id],
            cluster_ids=[], versions=[], set_cover=True,
        )
        s.commit()
        pid = result["person_id"]

    with Session() as s:
        person = s.get(Person, pid)
        assert person is not None
        assert person.cover_crop_sha == r1_crop
        ref1 = s.get(PersonReference, r1_id)
        ref2 = s.get(PersonReference, r2_id)
        assert ref1.person_id == pid
        assert ref2.person_id == pid


def test_create_person_multi_ref_undo_detaches_all(tmp_path):
    """undo() after create_person_from_reference([r1,r2]) detaches BOTH refs
    and deletes the person without a FK violation."""
    eng, Session = _make_session(tmp_path)
    with Session() as s:
        r1 = _mk_ref(s, "c" * 64, axis=0)
        r2 = _mk_ref(s, "d" * 64, axis=1)
        r1_id, r2_id = r1.id, r2.id
        s.commit()

    with Session() as s:
        result = rv.create_person_from_reference(
            s, name="UndoMe", reference_ids=[r1_id, r2_id],
            cluster_ids=[], versions=[], set_cover=True,
        )
        token = result["undo_token"]
        pid = result["person_id"]
        s.commit()

    # undo — no FK violation, person deleted, both refs detached
    with Session() as s:
        rv.undo(s, token)
        s.commit()

    with Session() as s:
        assert s.get(Person, pid) is None
        assert s.get(PersonReference, r1_id).person_id is None
        assert s.get(PersonReference, r2_id).person_id is None


# ---------------------------------------------------------------------------
# attach_reference — array form
# ---------------------------------------------------------------------------

def test_attach_reference_multiple(tmp_path):
    """attach_reference([r1,r2]) attaches both refs; cover from first."""
    eng, Session = _make_session(tmp_path)
    with Session() as s:
        person = Person(name="Existing")
        s.add(person)
        s.flush()
        r1 = _mk_ref(s, "e" * 64, axis=0)
        r2 = _mk_ref(s, "f" * 64, axis=1)
        pid, r1_id, r2_id = person.id, r1.id, r2.id
        r1_crop = r1.crop_sha
        s.commit()

    with Session() as s:
        rv.attach_reference(
            s, person_id=pid, reference_ids=[r1_id, r2_id],
            cluster_ids=[], versions=[], set_cover=True,
        )
        s.commit()

    with Session() as s:
        p = s.get(Person, pid)
        assert p.cover_crop_sha == r1_crop
        assert s.get(PersonReference, r1_id).person_id == pid
        assert s.get(PersonReference, r2_id).person_id == pid


def test_attach_reference_multi_undo_detaches_all(tmp_path):
    """undo() after attach_reference([r1,r2]) detaches both refs; person kept."""
    eng, Session = _make_session(tmp_path)
    with Session() as s:
        person = Person(name="Keep")
        s.add(person)
        s.flush()
        r1 = _mk_ref(s, "g" * 64, axis=0)
        r2 = _mk_ref(s, "h" * 64, axis=1)
        pid, r1_id, r2_id = person.id, r1.id, r2.id
        old_cover = "old" + "0" * 61
        person.cover_crop_sha = old_cover
        s.commit()

    with Session() as s:
        result = rv.attach_reference(
            s, person_id=pid, reference_ids=[r1_id, r2_id],
            cluster_ids=[], versions=[], set_cover=True,
        )
        token = result["undo_token"]
        s.commit()

    with Session() as s:
        rv.undo(s, token)
        s.commit()

    with Session() as s:
        p = s.get(Person, pid)
        assert p is not None  # person kept
        assert p.cover_crop_sha == old_cover  # cover restored
        assert s.get(PersonReference, r1_id).person_id is None
        assert s.get(PersonReference, r2_id).person_id is None


# ---------------------------------------------------------------------------
# Back-compat: legacy single reference_id kwarg still works
# ---------------------------------------------------------------------------

def test_create_person_legacy_single_reference_id(tmp_path):
    """Callers passing reference_id (singular) still work via back-compat shim."""
    eng, Session = _make_session(tmp_path)
    with Session() as s:
        r1 = _mk_ref(s, "i" * 64, axis=0)
        r1_id = r1.id
        s.commit()

    with Session() as s:
        result = rv.create_person_from_reference(
            s, name="Legacy", reference_id=r1_id,
            cluster_ids=[], versions=[], set_cover=True,
        )
        s.commit()
        pid = result["person_id"]

    with Session() as s:
        assert s.get(PersonReference, r1_id).person_id == pid

    # undo should also detach the single (fresh, unattached) ref
    with Session() as s:
        r2 = _mk_ref(s, "k" * 64, axis=1)
        r2_id = r2.id
        s.commit()
    with Session() as s:
        result2 = rv.create_person_from_reference(
            s, name="Legacy2", reference_id=r2_id,
            cluster_ids=[], versions=[], set_cover=False,
        )
        token = result2["undo_token"]
        s.commit()

    with Session() as s:
        rv.undo(s, token)
        s.commit()

    with Session() as s:
        assert s.get(PersonReference, r2_id).person_id is None


def test_create_person_rejects_already_attached_reference(tmp_path):
    """A reference attached to person X must not be silently re-parented by a
    second create (the attach endpoints already reject this; create must too),
    and the failed attempt must leave the original attachment intact."""
    eng, Session = _make_session(tmp_path)
    with Session() as s:
        r1 = _mk_ref(s, "l" * 64, axis=0)
        r1_id = r1.id
        s.commit()

    with Session() as s:
        result = rv.create_person_from_reference(
            s, name="Owner", reference_id=r1_id,
            cluster_ids=[], versions=[], set_cover=True,
        )
        s.commit()
        owner_pid = result["person_id"]

    with Session() as s:
        with pytest.raises(rv.ReviewError, match="reference_already_attached"):
            rv.create_person_from_reference(
                s, name="Thief", reference_id=r1_id,
                cluster_ids=[], versions=[], set_cover=True,
            )
        s.rollback()

    with Session() as s:
        assert s.get(PersonReference, r1_id).person_id == owner_pid


def test_attach_undo_restores_prior_owner(tmp_path):
    """Undoing an attach restores the reference's PRIOR person_id instead of
    unconditionally detaching (a ref re-attached to its own person must survive
    the undo attached)."""
    eng, Session = _make_session(tmp_path)
    with Session() as s:
        person = Person(name="Keeper")
        s.add(person)
        s.flush()
        r1 = _mk_ref(s, "m" * 64, axis=0)
        r1.person_id = person.id            # already attached to this person
        pid, r1_id = person.id, r1.id
        s.commit()

    with Session() as s:
        res = rv.attach_reference(
            s, person_id=pid, reference_id=r1_id,
            cluster_ids=[], versions=[], set_cover=True,
        )
        token = res["undo_token"]
        s.commit()

    with Session() as s:
        rv.undo(s, token)
        s.commit()

    with Session() as s:
        assert s.get(PersonReference, r1_id).person_id == pid


def test_attach_reference_legacy_single_reference_id(tmp_path):
    """attach_reference with old reference_id (singular) kwarg still works."""
    eng, Session = _make_session(tmp_path)
    with Session() as s:
        person = Person(name="LegacyP")
        s.add(person)
        s.flush()
        r1 = _mk_ref(s, "j" * 64, axis=0)
        pid, r1_id = person.id, r1.id
        s.commit()

    with Session() as s:
        rv.attach_reference(
            s, person_id=pid, reference_id=r1_id,
            cluster_ids=[], versions=[], set_cover=False,
        )
        s.commit()

    with Session() as s:
        assert s.get(PersonReference, r1_id).person_id == pid


# ---------------------------------------------------------------------------
# Empty reference_ids guard — must raise ReviewError, never create a phantom person
# ---------------------------------------------------------------------------

def test_create_person_from_reference_empty_list_raises(tmp_path):
    """create_person_from_reference(reference_ids=[]) must raise ReviewError
    and must NOT insert a Person row."""
    eng, Session = _make_session(tmp_path)
    with Session() as s:
        with pytest.raises(rv.ReviewError, match="no references provided"):
            rv.create_person_from_reference(
                s, name="Ghost", reference_ids=[],
                cluster_ids=[], versions=[], set_cover=True,
            )
        # rollback implicitly — but verify no Person was flushed either
        from sqlalchemy import select as _sel
        persons = list(s.scalars(_sel(Person)))
        assert persons == [], "phantom Person row must not be created"
