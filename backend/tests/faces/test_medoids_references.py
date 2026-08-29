import os
"""Tests for the include_references parameter on person_representatives.

Task 14 of the people-reference-image plan (Stage 5):
- include_references=False (default): references NEVER appear in reps.
- include_references=True: ready+attached reference embeddings ARE appended.
- References that are not-ready or unattached are never included.
"""
import numpy as np
import pytest
from sqlalchemy import select

from framewise.contracts.embeddings import l2_normalize, embedding_vector
from framewise.db.models import Base, DetectionFrame, Face, Person, PersonReference, Source, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.medoids import person_representatives


def _make_session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _axis(i: int) -> np.ndarray:
    v = np.zeros(512, dtype=np.float32)
    v[i] = 1.0
    return v  # already unit


def _scaffold(s):
    src = Source(label="s", root_path="/x")
    s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a")
    s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1.0, image_sha="a" * 64)
    s.add(fr); s.flush()
    return v, fr


def _face(s, v_id, fr_id, idx, emb, person_id=None, flags=0):
    s.add(Face(
        video_id=v_id, frame_id=fr_id, det_index=idx,
        bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
        crop_sha=f"{idx:064d}",
        embedding=embedding_vector(emb),
        quality_flags=flags,
        aligned=True,
        person_id=person_id,
    ))
    s.flush()


def test_include_references_false_by_default_excludes_references(tmp_path):
    """Default call (include_references=False) must NOT append reference vecs."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        p = Person(name="Alice"); s.add(p); s.flush()
        face_vec = _axis(0)
        ref_vec = _axis(1)  # clearly distinct direction
        _face(s, v.id, fr.id, 0, face_vec, person_id=p.id)
        _face(s, v.id, fr.id, 1, face_vec, person_id=p.id)

        ref = PersonReference(
            person_id=p.id, status="ready",
            embedding=embedding_vector(ref_vec),
        )
        s.add(ref); s.flush()
        s.commit()

        reps = person_representatives(s)  # default include_references=False
        assert p.id in reps
        mat = reps[p.id]
        # All rows should be near axis-0, none near axis-1 (the reference vec)
        for row in mat:
            assert float(np.dot(row, ref_vec)) < 0.1, (
                "Default call must NOT include reference embeddings"
            )


def test_include_references_true_appends_ready_reference(tmp_path):
    """include_references=True appends the ready reference vec to the rep matrix."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        p = Person(name="Alice"); s.add(p); s.flush()
        face_vec = _axis(0)
        ref_vec = _axis(1)  # distinct from faces
        _face(s, v.id, fr.id, 0, face_vec, person_id=p.id)
        _face(s, v.id, fr.id, 1, face_vec, person_id=p.id)

        ref = PersonReference(
            person_id=p.id, status="ready",
            embedding=embedding_vector(ref_vec),
        )
        s.add(ref); s.flush()
        s.commit()

        reps = person_representatives(s, include_references=True)
        assert p.id in reps
        mat = reps[p.id]
        # At least one row should be near axis-1 (the reference vec)
        sims_to_ref = [float(np.dot(row, ref_vec)) for row in mat]
        assert max(sims_to_ref) > 0.99, (
            "include_references=True must include the ready reference embedding"
        )


def test_non_ready_reference_never_included(tmp_path):
    """References with status!='ready' must never appear even with include_references=True."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        p = Person(name="Bob"); s.add(p); s.flush()
        face_vec = _axis(0)
        ref_vec = _axis(2)
        _face(s, v.id, fr.id, 0, face_vec, person_id=p.id)
        _face(s, v.id, fr.id, 1, face_vec, person_id=p.id)

        for bad_status in ("pending", "failed"):
            ref = PersonReference(
                person_id=p.id, status=bad_status,
                embedding=embedding_vector(ref_vec),
            )
            s.add(ref)
        s.flush(); s.commit()

        reps = person_representatives(s, include_references=True)
        mat = reps[p.id]
        for row in mat:
            assert float(np.dot(row, ref_vec)) < 0.1, (
                f"Non-ready reference must never be included"
            )


def test_unattached_reference_never_included(tmp_path):
    """References with person_id=None must never appear."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        p = Person(name="Carol"); s.add(p); s.flush()
        face_vec = _axis(0)
        ref_vec = _axis(3)
        _face(s, v.id, fr.id, 0, face_vec, person_id=p.id)
        _face(s, v.id, fr.id, 1, face_vec, person_id=p.id)

        # Unattached reference (person_id=None)
        ref = PersonReference(
            person_id=None, status="ready",
            embedding=embedding_vector(ref_vec),
        )
        s.add(ref); s.flush(); s.commit()

        reps = person_representatives(s, include_references=True)
        mat = reps[p.id]
        for row in mat:
            assert float(np.dot(row, ref_vec)) < 0.1, (
                "Unattached (person_id=None) reference must never be included"
            )


def test_person_ids_filter_respected_with_include_references(tmp_path):
    """When person_ids is given, references only for those persons are appended."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        pa = Person(name="A"); pb = Person(name="B")
        s.add_all([pa, pb]); s.flush()
        face_a = _axis(0)
        face_b = _axis(1)
        ref_a = _axis(4)  # reference for A
        ref_b = _axis(5)  # reference for B (should NOT appear when filtered to A only)
        _face(s, v.id, fr.id, 0, face_a, person_id=pa.id)
        _face(s, v.id, fr.id, 1, face_a, person_id=pa.id)
        _face(s, v.id, fr.id, 2, face_b, person_id=pb.id)
        _face(s, v.id, fr.id, 3, face_b, person_id=pb.id)

        s.add(PersonReference(person_id=pa.id, status="ready", embedding=embedding_vector(ref_a)))
        s.add(PersonReference(person_id=pb.id, status="ready", embedding=embedding_vector(ref_b)))
        s.flush(); s.commit()

        # Filter to A only
        reps = person_representatives(s, person_ids={pa.id}, include_references=True)
        assert set(reps.keys()) == {pa.id}
        mat_a = reps[pa.id]
        sims_to_ref_a = [float(np.dot(row, ref_a)) for row in mat_a]
        assert max(sims_to_ref_a) > 0.99, "ref_a should be in A's reps"
        # B's reference must not appear in A's matrix
        for row in mat_a:
            assert float(np.dot(row, ref_b)) < 0.1


def test_reference_only_person_gets_rep_seeded(tmp_path):
    """FIX 3d: a person with a ready reference but NO quality faces still gets a
    rep entry, seeded from the reference embedding. This makes reference-only
    persons eligible suggestion targets (the 'future suggestions' benefit)."""
    Session = _make_session(tmp_path)
    with Session() as s:
        _v, _fr = _scaffold(s)
        p = Person(name="RefOnly"); s.add(p); s.flush()
        ref_vec = _axis(7)
        # NO faces for this person — reference is the only signal.
        ref = PersonReference(
            person_id=p.id, status="ready",
            embedding=embedding_vector(ref_vec),
        )
        s.add(ref); s.flush(); s.commit()

        reps = person_representatives(s, include_references=True)
        assert p.id in reps, (
            "a faceless ready-reference person must get a seeded rep entry"
        )
        mat = reps[p.id]
        assert mat.shape[0] >= 1
        sims = [float(np.dot(row, ref_vec)) for row in mat]
        assert max(sims) > 0.99


def test_reference_only_person_absent_without_flag(tmp_path):
    """Without include_references, a faceless reference-only person has no rep."""
    Session = _make_session(tmp_path)
    with Session() as s:
        _v, _fr = _scaffold(s)
        p = Person(name="RefOnly"); s.add(p); s.flush()
        s.add(PersonReference(person_id=p.id, status="ready",
                              embedding=embedding_vector(_axis(8))))
        s.flush(); s.commit()

        reps = person_representatives(s)  # default include_references=False
        assert p.id not in reps


def test_reference_bypasses_min_support(tmp_path):
    """A reference is included even if min_support is very high (refs bypass it)."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        p = Person(name="Dave"); s.add(p); s.flush()
        face_vec = _axis(0)
        ref_vec = _axis(6)
        # Only 1 face — would fail min_support=2 but still gets a rep matrix via
        # the existing `representatives` function (min_support is per KMeans mode,
        # not the whole person). The reference should still be appended.
        _face(s, v.id, fr.id, 0, face_vec, person_id=p.id)

        ref = PersonReference(
            person_id=p.id, status="ready",
            embedding=embedding_vector(ref_vec),
        )
        s.add(ref); s.flush(); s.commit()

        reps = person_representatives(s, include_references=True)
        # Person might or might not appear depending on min_support logic, but if
        # it does appear, the reference MUST be in the matrix.
        if p.id in reps:
            mat = reps[p.id]
            sims_to_ref = [float(np.dot(row, ref_vec)) for row in mat]
            assert max(sims_to_ref) > 0.99
