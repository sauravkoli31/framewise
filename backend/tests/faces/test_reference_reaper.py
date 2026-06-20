"""Reaper for abandoned (unattached) reference rows + their temp files/artifacts."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import Base, Face, Person, PersonReference, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.reference_reaper import reap_unattached_references
from framewise.media import reference_store


def _setup(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    eng = make_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    Base.metadata.create_all(eng)
    return data, make_session_factory(eng)


def _write_ref_artifacts(data, image_sha, crop_sha):
    """Create stub artifact files for a reference's shas."""
    for kind, sha in ((ArtifactKind.REFERENCE, image_sha), (ArtifactKind.CROP, crop_sha)):
        p = artifact_path(data, kind, sha)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")


SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
SHA_D = "d" * 64


def test_reaper_removes_only_old_unattached(tmp_path):
    data, Session = _setup(tmp_path)
    now = datetime(2026, 6, 20, 12, 0, 0, tzinfo=timezone.utc)
    old = now - timedelta(hours=48)
    recent = now - timedelta(hours=1)

    with Session() as s:
        person = Person(name="P")
        s.add(person); s.flush()

        # 1. OLD + unattached -> reaped; artifacts unlinked (unreferenced)
        r_old = PersonReference(status="ready", person_id=None,
                                image_sha=SHA_A, crop_sha=SHA_B, created_at=old)
        # 2. RECENT + unattached -> kept
        r_recent = PersonReference(status="ready", person_id=None,
                                   image_sha=SHA_C, crop_sha=SHA_C, created_at=recent)
        # 3. OLD + attached -> kept
        r_attached = PersonReference(status="ready", person_id=person.id,
                                     image_sha=SHA_D, crop_sha=SHA_D, created_at=old)
        s.add_all([r_old, r_recent, r_attached]); s.commit()
        old_id, recent_id, attached_id = r_old.id, r_recent.id, r_attached.id

    _write_ref_artifacts(data, SHA_A, SHA_B)
    reference_store.write_pending(data, old_id, b"pending-bytes")
    reference_store.write_pending(data, recent_id, b"keep-me")

    with Session() as s:
        n = reap_unattached_references(s, ttl_hours=24, now=now,
                                       data_dir=data)
        s.commit()

    assert n == 1
    with Session() as s:
        ids = set(s.scalars(select(PersonReference.id)))
        assert old_id not in ids
        assert recent_id in ids and attached_id in ids

    # old ref's pending temp + artifacts removed; recent's pending kept
    assert not reference_store.pending_path(data, old_id).exists()
    assert reference_store.pending_path(data, recent_id).exists()
    assert not artifact_path(data, ArtifactKind.REFERENCE, SHA_A).exists()
    assert not artifact_path(data, ArtifactKind.CROP, SHA_B).exists()


def test_reaper_keeps_artifact_shared_by_another_row(tmp_path):
    data, Session = _setup(tmp_path)
    now = datetime(2026, 6, 20, 12, 0, 0, tzinfo=timezone.utc)
    old = now - timedelta(hours=48)

    with Session() as s:
        # old unattached holds SHA_A as image_sha; a SECOND (recent) row shares it
        r_old = PersonReference(status="ready", person_id=None,
                                image_sha=SHA_A, crop_sha=SHA_B, created_at=old)
        r_other = PersonReference(status="ready", person_id=None,
                                  image_sha=SHA_A, crop_sha=SHA_B,
                                  created_at=now - timedelta(hours=1))
        s.add_all([r_old, r_other]); s.commit()

    _write_ref_artifacts(data, SHA_A, SHA_B)

    with Session() as s:
        n = reap_unattached_references(s, ttl_hours=24, now=now, data_dir=data)
        s.commit()

    assert n == 1
    # shared shas survive because r_other still references them
    assert artifact_path(data, ArtifactKind.REFERENCE, SHA_A).exists()
    assert artifact_path(data, ArtifactKind.CROP, SHA_B).exists()


def test_reaper_default_now_and_empty(tmp_path):
    data, Session = _setup(tmp_path)
    with Session() as s:
        # nothing to reap -> 0, and now defaults to utcnow without error
        assert reap_unattached_references(s, data_dir=data) == 0
