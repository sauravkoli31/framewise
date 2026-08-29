import os
"""Purge wiring for REFERENCE artifacts and PersonReference crop_sha.

Tests that purge_source:
1. Unlinks a REFERENCE artifact (image_sha) when the person becomes orphaned
   (all their faces are in the purged source) and no other PersonReference holds the sha.
2. Keeps the REFERENCE artifact when another PersonReference shares the sha.
3. Keeps the CROP artifact when a PersonReference references the same crop_sha
   (even after the Face in the purged source is removed).
"""
from pathlib import Path

import pytest
from sqlalchemy import select

from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import (
    Base, Source, Video, DetectionFrame, Face, Person, FaceCluster,
    PersonReference,
)
from framewise.db.session import make_engine, make_session_factory
from framewise.sources.service import purge_source


def _session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _write_artifact(data_dir: Path, kind: ArtifactKind, sha: str) -> Path:
    p = artifact_path(data_dir, kind, sha)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    return p


def _seed_source_with_person_face(s, source_label, person, crop_sha):
    """Seed source → video → frame → face linked to the given person."""
    src = Source(label=source_label, root_path=source_label)
    s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path=f"{source_label}/v.mp4",
              content_hash=f"h{source_label}", filename="v.mp4")
    s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1.0, image_sha="d" * 64)
    s.add(fr); s.flush()
    face = Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                det_score=0.9, crop_sha=crop_sha, quality_flags=0, aligned=True,
                person_id=person.id)
    s.add(face); s.flush()
    return src.id, v.id


def test_purge_unlinks_reference_artifact_when_person_orphaned(tmp_path):
    """When a person has only faces in the purged source (becomes orphaned),
    purge_source must delete their PersonReference rows and unlink REFERENCE
    artifacts whose image_sha is no longer held by any remaining PersonReference."""
    data = tmp_path / "data"
    Session = _session(tmp_path)
    image_sha = "ab" * 32
    crop_sha = "cd" * 32

    with Session() as s:
        person = Person(name="Alice"); s.add(person); s.flush()
        src_id, _ = _seed_source_with_person_face(s, "/a", person, crop_sha)
        ref = PersonReference(person_id=person.id, status="ready",
                              image_sha=image_sha, crop_sha=crop_sha)
        s.add(ref); s.flush()
        s.commit()

    ref_path = _write_artifact(data, ArtifactKind.REFERENCE, image_sha)
    crop_path = _write_artifact(data, ArtifactKind.CROP, crop_sha)

    with Session() as s:
        purge_source(s, src_id, data, keep_source=False)
        s.commit()

    # Person was orphaned → PersonReference deleted → no row holds image_sha
    assert not ref_path.exists(), (
        "REFERENCE artifact must be unlinked when its PersonReference is deleted "
        "via orphan-person purge"
    )
    # Both the Face and the PersonReference holding crop_sha were purged → crop unlinked
    assert not crop_path.exists(), (
        "CROP artifact must be unlinked when no Face or PersonReference row holds crop_sha"
    )


def test_purge_keeps_reference_artifact_when_shared(tmp_path):
    """When two PersonReferences share image_sha and only one person is orphaned,
    the REFERENCE artifact must NOT be unlinked (the other ref still holds it)."""
    data = tmp_path / "data"
    Session = _session(tmp_path)
    image_sha = "ef" * 32
    crop_sha_a = "11" * 32

    with Session() as s:
        p1 = Person(name="PersonA"); p2 = Person(name="PersonB")
        s.add_all([p1, p2]); s.flush()
        # p1 has only faces in source A (will be orphaned)
        src_id, _ = _seed_source_with_person_face(s, "/a", p1, crop_sha_a)
        # p2 has no faces in source A (survives)
        ref1 = PersonReference(person_id=p1.id, status="ready",
                               image_sha=image_sha, crop_sha=crop_sha_a)
        ref2 = PersonReference(person_id=p2.id, status="ready",
                               image_sha=image_sha, crop_sha="22" * 32)
        s.add_all([ref1, ref2]); s.flush()
        s.commit()

    ref_path = _write_artifact(data, ArtifactKind.REFERENCE, image_sha)
    _write_artifact(data, ArtifactKind.CROP, crop_sha_a)

    with Session() as s:
        purge_source(s, src_id, data, keep_source=False)
        s.commit()

    # p2's ref still holds image_sha → REFERENCE artifact must be kept
    assert ref_path.exists(), (
        "REFERENCE artifact must be kept while another PersonReference still holds image_sha"
    )


def test_purge_keeps_crop_when_person_reference_holds_it(tmp_path):
    """When a PersonReference holds crop_sha, purging the source whose Face also
    used that crop must NOT unlink the crop (PersonReference still references it)."""
    data = tmp_path / "data"
    Session = _session(tmp_path)
    crop_sha = "fa" * 32

    with Session() as s:
        # Person with faces in TWO sources — so not orphaned after A is purged
        p = Person(name="Bob"); s.add(p); s.flush()
        src_a_id, _ = _seed_source_with_person_face(s, "/a", p, crop_sha)
        # Second source to keep person alive
        src_b = Source(label="/b", root_path="/b"); s.add(src_b); s.flush()
        vb = Video(source_id=src_b.id, abs_path="/b/v.mp4",
                   content_hash="hb", filename="b.mp4")
        s.add(vb); s.flush()
        frb = DetectionFrame(video_id=vb.id, ts_seconds=1.0, image_sha="e" * 64)
        s.add(frb); s.flush()
        s.add(Face(video_id=vb.id, frame_id=frb.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                   det_score=0.9, crop_sha="bb" * 32, quality_flags=0,
                   aligned=True, person_id=p.id))
        s.flush()
        # PersonReference shares the crop_sha from source A
        ref = PersonReference(person_id=p.id, status="ready",
                              image_sha="cc" * 32, crop_sha=crop_sha)
        s.add(ref); s.flush()
        s.commit()

    crop_path = _write_artifact(data, ArtifactKind.CROP, crop_sha)
    _write_artifact(data, ArtifactKind.REFERENCE, "cc" * 32)

    with Session() as s:
        purge_source(s, src_a_id, data, keep_source=False)
        s.commit()

    # PersonReference still holds crop_sha → crop must survive
    assert crop_path.exists(), (
        "CROP artifact must be kept while a PersonReference row still references crop_sha"
    )


def test_purge_unlinks_exclusive_reference_crop_when_person_orphaned(tmp_path):
    """When a PersonReference holds a crop_sha that is NOT shared by any Face,
    orphan-purging the owning person must unlink that exclusive crop artifact."""
    data = tmp_path / "data"
    Session = _session(tmp_path)
    face_crop_sha = "77" * 32
    ref_crop_sha = "88" * 32   # exclusive to PersonReference — no Face uses this
    image_sha = "99" * 32

    with Session() as s:
        person = Person(name="Carol"); s.add(person); s.flush()
        # Person's only faces are in this source (orphaned after purge)
        src_id, _ = _seed_source_with_person_face(s, "/c", person, face_crop_sha)
        # PersonReference has its OWN crop_sha not used by any Face
        ref = PersonReference(person_id=person.id, status="ready",
                              image_sha=image_sha, crop_sha=ref_crop_sha)
        s.add(ref); s.flush()
        s.commit()

    _write_artifact(data, ArtifactKind.REFERENCE, image_sha)
    _write_artifact(data, ArtifactKind.CROP, face_crop_sha)
    exclusive_crop_path = _write_artifact(data, ArtifactKind.CROP, ref_crop_sha)

    with Session() as s:
        purge_source(s, src_id, data, keep_source=False)
        s.commit()

    # PersonReference was deleted (person orphaned) → exclusive crop_sha has no remaining holder
    assert not exclusive_crop_path.exists(), (
        "CROP artifact exclusive to a deleted PersonReference must be unlinked after purge"
    )
