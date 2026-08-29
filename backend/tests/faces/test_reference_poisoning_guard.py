import os
"""Task 15: Poisoning-guard tests.

Invariant: references feed ONLY the suggestion path (include_references=True).
auto-assign (assign_online) and auto-merge (auto_merge_persons) must NEVER see
reference embeddings (include_references must stay False on those call sites).

Tests:
  (a) Behavioral: suggestion ranking surfaces a person whose only signal toward
      the query vector comes from a reference (faces point elsewhere).
  (b) Behavioral guard: assign_online does NOT auto-assign a face to a person
      when the only thing pulling the face in is a reference embedding (faces
      point away); the reference must not be seen.
  (c) Behavioral guard: auto_merge_persons does NOT merge two persons when the
      only cross-person similarity is from one person's reference (faces orthogonal).
  (d) Kwarg-inspection backstop: spy on person_representatives at the assign_online
      and auto_merge call sites to assert include_references is NOT True there.
  (e) Kwarg-inspection: spy at the suggest call site to assert include_references
      IS True there.
"""
import json
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from framewise.contracts.embeddings import l2_normalize, embedding_vector
from framewise.db.models import (
    Base, DetectionFrame, Face, FaceCluster, Person, PersonReference, Source, Video,
)
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.cluster import assign_online
from framewise.faces.merge import auto_merge_persons
from framewise.faces.suggest import cluster_suggestions


def _make_session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _axis(i: int) -> np.ndarray:
    v = np.zeros(512, dtype=np.float32)
    v[i] = 1.0
    return v


def _scaffold(s):
    src = Source(label="s", root_path="/x")
    s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a")
    s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1.0, image_sha="a" * 64)
    s.add(fr); s.flush()
    return v, fr


def _face(s, v_id, fr_id, idx, emb, person_id=None, flags=0, locked=False, cluster_id=None):
    f = Face(
        video_id=v_id, frame_id=fr_id, det_index=idx,
        bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
        crop_sha=f"{idx:064d}",
        embedding=embedding_vector(emb),
        quality_flags=flags,
        aligned=True,
        person_id=person_id,
        locked=locked,
        cluster_id=cluster_id,
    )
    s.add(f); s.flush(); return f


# ---------------------------------------------------------------------------
# (a) Suggestion path: reference pulls person into suggestion results
# ---------------------------------------------------------------------------
def test_suggestion_ranking_uses_reference(tmp_path):
    """A reference embedding for person P causes P to appear as a suggestion for
    an unreviewed cluster whose centroid is near the reference, even though P's
    faces point in a DIFFERENT direction."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)

        # Person P: faces on axis-0 (far from axis-7)
        p = Person(name="P"); s.add(p); s.flush()
        face_vec = _axis(0)
        for i in range(3):
            _face(s, v.id, fr.id, i, face_vec, person_id=p.id, locked=True)

        # P's reference points toward axis-7
        ref_vec = _axis(7)
        ref = PersonReference(person_id=p.id, status="ready", embedding=embedding_vector(ref_vec))
        s.add(ref); s.flush()

        # Unreviewed cluster whose centroid is near axis-7 (matches reference, not faces)
        cluster_centroid = _axis(7)
        c = FaceCluster(size=2, status="unreviewed", version=1,
                        centroid=embedding_vector(cluster_centroid))
        s.add(c); s.flush()
        s.commit()

        # With include_references=True at suggestion path, P should surface
        out = cluster_suggestions(s, [c.id])
        person_ids_suggested = [g["person_id"] for g in out[c.id]]
        assert p.id in person_ids_suggested, (
            "Suggestion path must surface person P whose reference is near the cluster centroid"
        )


def test_suggestion_does_not_surface_person_without_reference(tmp_path):
    """Baseline: without a reference, P (whose faces are far from the cluster) does
    NOT appear in suggestions for that cluster."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)

        p = Person(name="P"); s.add(p); s.flush()
        face_vec = _axis(0)  # far from cluster centroid (axis-7)
        for i in range(3):
            _face(s, v.id, fr.id, i, face_vec, person_id=p.id, locked=True)

        # NO reference for P
        cluster_centroid = _axis(7)
        c = FaceCluster(size=2, status="unreviewed", version=1,
                        centroid=embedding_vector(cluster_centroid))
        s.add(c); s.flush()
        s.commit()

        out = cluster_suggestions(s, [c.id])
        person_ids_suggested = [g["person_id"] for g in out[c.id]]
        assert p.id not in person_ids_suggested, (
            "Without a reference, P (faces far from cluster) must NOT appear in suggestions"
        )


# ---------------------------------------------------------------------------
# (b) Guard: assign_online does NOT pull in a face via reference
# ---------------------------------------------------------------------------
def test_assign_online_ignores_references(tmp_path):
    """assign_online must not auto-assign a new face to person P when:
    - P's quality faces are on axis-0 (far from the new face)
    - P's reference is on axis-8 (near the new face)
    The reference must NOT pull the face in."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)

        p = Person(name="P"); s.add(p); s.flush()
        face_vec = _axis(0)
        # P's quality faces — well below assign threshold from axis-8
        for i in range(3):
            _face(s, v.id, fr.id, i, face_vec, person_id=p.id)

        # P's reference near axis-8
        ref_vec = _axis(8)
        ref = PersonReference(person_id=p.id, status="ready", embedding=embedding_vector(ref_vec))
        s.add(ref); s.flush()

        # New unassigned face near axis-8 (matches reference, not P's faces)
        new_face = _face(s, v.id, fr.id, 99, _axis(8))
        s.commit()

        assigned = assign_online(s, v.id)
        s.refresh(new_face)
        assert new_face.person_id is None, (
            "assign_online must NOT assign the face to P via P's reference embedding"
        )
        assert assigned == 0


# ---------------------------------------------------------------------------
# (c) Guard: auto_merge does NOT merge persons via reference
# ---------------------------------------------------------------------------
def test_auto_merge_ignores_references(tmp_path):
    """auto_merge_persons must not merge two persons when:
    - Person A's quality faces are on axis-0
    - Person B's quality faces are on axis-9 (far from A's faces, below MERGE_COS)
    - Person A has a reference near axis-9
    The reference must NOT cause A and B to merge."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)

        # Person A: faces on axis-0
        pa = Person(name="A"); s.add(pa); s.flush()
        for i in range(3):
            _face(s, v.id, fr.id, i, _axis(0), person_id=pa.id)

        # Person B: faces on axis-9 (orthogonal to A's faces)
        pb = Person(name="B"); s.add(pb); s.flush()
        for i in range(3, 6):
            _face(s, v.id, fr.id, i, _axis(9), person_id=pb.id)

        # A has a reference near axis-9 (same direction as B)
        ref = PersonReference(person_id=pa.id, status="ready", embedding=embedding_vector(_axis(9)))
        s.add(ref); s.flush()
        s.commit()

        result = auto_merge_persons(s)
        # A and B must NOT be merged (their face-based reps are orthogonal)
        s.expire_all()
        # Both persons should still exist
        persons_remaining = s.execute(
            __import__("sqlalchemy", fromlist=["select"]).select(Person.id)
        ).scalars().all()
        assert pa.id in persons_remaining, "Person A must not be deleted by auto_merge"
        assert pb.id in persons_remaining, "Person B must not be deleted by auto_merge"
        assert result["merged_groups"] == 0, (
            "auto_merge must not merge A and B — only A's reference is near B's faces"
        )


# ---------------------------------------------------------------------------
# (d) Kwarg-inspection backstop: assign_online and auto_merge never pass
#     include_references=True to person_representatives
# ---------------------------------------------------------------------------
def test_assign_online_never_passes_include_references_true(tmp_path):
    """Structural guard: assign_online never calls person_representatives with
    include_references=True (or any truthy value for that parameter)."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        s.commit()

        captured_calls = []

        import framewise.faces.cluster as cluster_mod
        original = cluster_mod.person_representatives

        def spy(*args, **kwargs):
            captured_calls.append(kwargs.copy())
            return original(*args, **kwargs)

        with patch.object(cluster_mod, "person_representatives", side_effect=spy):
            assign_online(s, v.id)

        assert len(captured_calls) >= 1, "person_representatives must be called by assign_online"
        for call_kwargs in captured_calls:
            assert call_kwargs.get("include_references", False) is not True, (
                "assign_online must NOT pass include_references=True to person_representatives"
            )


def test_auto_merge_never_passes_include_references_true(tmp_path):
    """Structural guard: auto_merge_persons never calls person_representatives with
    include_references=True."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        s.commit()

        captured_calls = []

        import framewise.faces.merge as merge_mod
        original = merge_mod.person_representatives

        def spy(*args, **kwargs):
            captured_calls.append(kwargs.copy())
            return original(*args, **kwargs)

        with patch.object(merge_mod, "person_representatives", side_effect=spy):
            auto_merge_persons(s)

        assert len(captured_calls) >= 1, (
            "person_representatives must be called by auto_merge_persons"
        )
        for call_kwargs in captured_calls:
            assert call_kwargs.get("include_references", False) is not True, (
                "auto_merge must NOT pass include_references=True to person_representatives"
            )


# ---------------------------------------------------------------------------
# (e) Kwarg-inspection: suggestion path DOES pass include_references=True
# ---------------------------------------------------------------------------
def test_suggest_passes_include_references_true(tmp_path):
    """Structural guard: cluster_suggestions calls person_representatives with
    include_references=True (the only path that should)."""
    Session = _make_session(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        # Need a confirmed person (locked face) for suggestions to call reps at all
        p = Person(name="P"); s.add(p); s.flush()
        _face(s, v.id, fr.id, 0, _axis(0), person_id=p.id, locked=True)
        c = FaceCluster(size=1, status="unreviewed", version=1,
                        centroid=embedding_vector(_axis(0)))
        s.add(c); s.flush()
        s.commit()

        captured_calls = []

        import framewise.faces.suggest as suggest_mod
        original = suggest_mod.person_representatives

        def spy(*args, **kwargs):
            captured_calls.append(kwargs.copy())
            return original(*args, **kwargs)

        with patch.object(suggest_mod, "person_representatives", side_effect=spy):
            cluster_suggestions(s, [c.id])

        assert len(captured_calls) >= 1, (
            "person_representatives must be called by cluster_suggestions"
        )
        any_include_true = any(
            kw.get("include_references") is True for kw in captured_calls
        )
        assert any_include_true, (
            "cluster_suggestions must call person_representatives with include_references=True"
        )
