"""Task 19 — confirm (POST /people), attach, and DELETE-reference endpoints.

- ``POST /people`` creates a person from a ready reference + confirmed clusters
  (version-guarded, undoable via the existing ``/actions/undo`` route).
- ``POST /people/{id}/references/{ref_id}/attach`` attaches a ready reference to
  an existing person; rejects a reference already bound to a DIFFERENT person.
- ``DELETE /people/{id}/references/{ref_id}`` biometric-erases the reference row
  + embedding, unlinks REFERENCE/CROP artifacts ONLY when unreferenced, and
  clears the person cover when it pointed at the deleted ref's crop.

DB is pinned to a fresh per-test legacy database via ``make_client`` (the dev .env points
at a live un-migrated Postgres).
"""
import numpy as np
from sqlalchemy import func, select

from framewise.contracts.embeddings import l2_normalize, embedding_vector
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import (DetectionFrame, Face, FaceCluster, Person,
                                 PersonReference, Source, Video)
from framewise.db.session import make_session_factory

from ._helpers import make_client


def _no_leak(body: dict) -> None:
    blob = str(body)
    assert "Traceback" not in blob
    assert "/Users/" not in blob and "/var/" not in blob and "site-packages" not in blob


def _vec(axis: int) -> np.ndarray:
    e = np.zeros(512, dtype=np.float32)
    e[axis] = 1.0
    return l2_normalize(e)


def _setup(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a" * 64); s.add(fr); s.flush()
    return v, fr


def _mk_cluster(s, v_id, fr_id, n, base_axis):
    c = FaceCluster(person_id=None, size=n, status="unreviewed", version=1)
    s.add(c); s.flush()
    emb = embedding_vector(_vec(base_axis))
    for i in range(n):
        s.add(Face(video_id=v_id, frame_id=fr_id, det_index=(base_axis * 100 + i),
                   bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9, crop_sha=f"{base_axis * 100 + i:064d}",
                   embedding=emb, quality_flags=0, aligned=True,
                   person_id=None, cluster_id=c.id))
    s.flush()
    return c


def _mk_reference(s, status="ready", crop_sha="ref" + "0" * 61,
                  image_sha="img" + "0" * 61, person_id=None):
    ref = PersonReference(person_id=person_id, status=status, crop_sha=crop_sha,
                          image_sha=image_sha, embedding=embedding_vector(_vec(5)))
    s.add(ref); s.flush()
    return ref


def _clear():
    from framewise.api.deps import get_engine
    get_engine.cache_clear()


# ------------------------------------------------------------------- POST /people

def test_create_person_from_reference_and_undo(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            v, fr = _setup(s)
            c1 = _mk_cluster(s, v.id, fr.id, 3, 0)
            c2 = _mk_cluster(s, v.id, fr.id, 2, 1)
            ref = _mk_reference(s)
            s.commit()
            ref_id, c1_id, c2_id = ref.id, c1.id, c2.id
            crop = ref.crop_sha

        r = client.post("/api/people", json={
            "name": "Mom", "reference_id": ref_id,
            "cluster_ids": [c1_id, c2_id], "versions": [1, 1], "set_cover": True})
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["name"] == "Mom"
        assert "id" in data and "undo_token" in data
        pid, token = data["id"], data["undo_token"]

        with make_session_factory(eng)() as s:
            person = s.get(Person, pid)
            assert person is not None and person.cover_crop_sha == crop
            assert s.get(PersonReference, ref_id).person_id == pid
            faces = list(s.scalars(select(Face).where(Face.cluster_id.in_([c1_id, c2_id]))))
            assert len(faces) == 5
            assert all(f.person_id == pid and f.locked for f in faces)

        # undo reverses it (reuse the existing /actions/undo route)
        u = client.post("/api/actions/undo", json={"undo_token": token})
        assert u.status_code == 200, u.text
        with make_session_factory(eng)() as s:
            assert s.get(Person, pid) is None
            assert s.get(PersonReference, ref_id).person_id is None
            for cid in (c1_id, c2_id):
                cc = s.get(FaceCluster, cid)
                assert cc.status == "unreviewed" and cc.version == 1
    finally:
        _clear()


def test_create_version_conflict_409(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            v, fr = _setup(s)
            c1 = _mk_cluster(s, v.id, fr.id, 2, 0)
            ref = _mk_reference(s)
            s.commit()
            ref_id, c1_id = ref.id, c1.id
        r = client.post("/api/people", json={
            "name": "X", "reference_id": ref_id,
            "cluster_ids": [c1_id], "versions": [99], "set_cover": True})
        assert r.status_code == 409, r.text
        assert r.json()["error"]["code"] == "cluster_superseded"
        _no_leak(r.json())
    finally:
        _clear()


def test_create_blank_name_400(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            v, fr = _setup(s)
            ref = _mk_reference(s)
            s.commit()
            ref_id = ref.id
        r = client.post("/api/people", json={
            "name": "   ", "reference_id": ref_id,
            "cluster_ids": [], "versions": [], "set_cover": True})
        assert r.status_code == 400, r.text
        _no_leak(r.json())
    finally:
        _clear()


def test_create_length_mismatch_400(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            v, fr = _setup(s)
            c1 = _mk_cluster(s, v.id, fr.id, 2, 0)
            ref = _mk_reference(s)
            s.commit()
            ref_id, c1_id = ref.id, c1.id
        r = client.post("/api/people", json={
            "name": "X", "reference_id": ref_id,
            "cluster_ids": [c1_id], "versions": [], "set_cover": True})
        assert r.status_code == 400, r.text
    finally:
        _clear()


def test_create_bad_reference_404(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/people", json={
            "name": "X", "reference_id": 99999,
            "cluster_ids": [], "versions": [], "set_cover": True})
        assert r.status_code == 404, r.text
    finally:
        _clear()


# ------------------------------------------------------------------- attach

def test_attach_reference_sets_cover_and_token(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            v, fr = _setup(s)
            person = Person(name="Existing", cover_crop_sha="old" + "0" * 61)
            s.add(person); s.flush()
            c1 = _mk_cluster(s, v.id, fr.id, 2, 0)
            ref = _mk_reference(s)
            s.commit()
            pid, ref_id, c1_id, crop = person.id, ref.id, c1.id, ref.crop_sha
        r = client.post(f"/api/people/{pid}/references/{ref_id}/attach", json={
            "cluster_ids": [c1_id], "versions": [1], "set_cover": True})
        assert r.status_code == 200, r.text
        assert "undo_token" in r.json()["data"]
        with make_session_factory(eng)() as s:
            assert s.get(Person, pid).cover_crop_sha == crop
            assert s.get(PersonReference, ref_id).person_id == pid
    finally:
        _clear()


def test_attach_cross_person_rejected_400(monkeypatch, tmp_path):
    """A reference already attached to a DIFFERENT person cannot be re-attached."""
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            v, fr = _setup(s)
            owner = Person(name="Owner"); s.add(owner); s.flush()
            target = Person(name="Target"); s.add(target); s.flush()
            ref = _mk_reference(s, person_id=owner.id)
            s.commit()
            owner_id, target_id, ref_id = owner.id, target.id, ref.id
        r = client.post(f"/api/people/{target_id}/references/{ref_id}/attach", json={
            "cluster_ids": [], "versions": [], "set_cover": True})
        assert r.status_code == 400, r.text
        assert r.json()["error"]["code"] == "reference_already_attached"
        # the original ownership is untouched
        with make_session_factory(eng)() as s:
            assert s.get(PersonReference, ref_id).person_id == owner_id
    finally:
        _clear()


def test_attach_same_person_allowed(monkeypatch, tmp_path):
    """Re-attaching to the SAME owner person is allowed (idempotent cover swap)."""
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            v, fr = _setup(s)
            owner = Person(name="Owner"); s.add(owner); s.flush()
            ref = _mk_reference(s, person_id=owner.id)
            s.commit()
            owner_id, ref_id, crop = owner.id, ref.id, ref.crop_sha
        r = client.post(f"/api/people/{owner_id}/references/{ref_id}/attach", json={
            "cluster_ids": [], "versions": [], "set_cover": True})
        assert r.status_code == 200, r.text
        with make_session_factory(eng)() as s:
            assert s.get(Person, owner_id).cover_crop_sha == crop
    finally:
        _clear()


def test_attach_bad_person_404(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            v, fr = _setup(s)
            ref = _mk_reference(s)
            s.commit()
            ref_id = ref.id
        r = client.post(f"/api/people/99999/references/{ref_id}/attach", json={
            "cluster_ids": [], "versions": [], "set_cover": True})
        assert r.status_code == 404, r.text
    finally:
        _clear()


# ------------------------------------------------------------------- DELETE

def _write_artifact(data_dir, kind, sha):
    p = artifact_path(data_dir, kind, sha)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"\xff\xd8artifact")
    return p


def test_delete_reference_removes_row_clears_cover_and_artifacts(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    data_dir = tmp_path / "data"
    try:
        crop_sha = "cc" * 32
        image_sha = "ed" * 32
        with make_session_factory(eng)() as s:
            person = Person(name="P", cover_crop_sha=crop_sha)
            s.add(person); s.flush()
            ref = _mk_reference(s, crop_sha=crop_sha, image_sha=image_sha,
                                person_id=person.id)
            s.commit()
            pid, ref_id = person.id, ref.id
        img_p = _write_artifact(data_dir, ArtifactKind.REFERENCE, image_sha)
        crop_p = _write_artifact(data_dir, ArtifactKind.CROP, crop_sha)

        r = client.delete(f"/api/people/{pid}/references/{ref_id}")
        assert r.status_code == 200, r.text
        assert r.json()["data"]["deleted"] is True

        with make_session_factory(eng)() as s:
            assert s.get(PersonReference, ref_id) is None
            # cover cleared because it pointed at the deleted ref's crop
            assert s.get(Person, pid).cover_crop_sha is None
        # both artifacts unlinked (nothing else references them)
        assert not img_p.exists()
        assert not crop_p.exists()
    finally:
        _clear()


def test_delete_reference_keeps_shared_artifacts(monkeypatch, tmp_path):
    """Crop shared by a Face, image_sha shared by another ref → both kept."""
    client, eng = make_client(monkeypatch, tmp_path)
    data_dir = tmp_path / "data"
    try:
        shared_crop = "dd" * 32
        shared_image = "ee" * 32
        with make_session_factory(eng)() as s:
            v, fr = _setup(s)
            # a Face that also uses shared_crop as its crop
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                       det_score=0.9, crop_sha=shared_crop, quality_flags=0,
                       aligned=True))
            person = Person(name="P"); s.add(person); s.flush()
            ref = _mk_reference(s, crop_sha=shared_crop, image_sha=shared_image,
                                person_id=person.id)
            # second ref sharing the same image_sha
            other = _mk_reference(s, crop_sha="ab" * 32, image_sha=shared_image)
            s.commit()
            pid, ref_id = person.id, ref.id
        img_p = _write_artifact(data_dir, ArtifactKind.REFERENCE, shared_image)
        crop_p = _write_artifact(data_dir, ArtifactKind.CROP, shared_crop)

        r = client.delete(f"/api/people/{pid}/references/{ref_id}")
        assert r.status_code == 200, r.text
        with make_session_factory(eng)() as s:
            assert s.get(PersonReference, ref_id) is None
        # both still on disk — shared with a surviving Face / PersonReference
        assert img_p.exists()
        assert crop_p.exists()
    finally:
        _clear()


def test_delete_reference_cover_preserved_when_not_the_ref(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            other_cover = "ff" * 32
            person = Person(name="P", cover_crop_sha=other_cover)
            s.add(person); s.flush()
            ref = _mk_reference(s, crop_sha="11" * 32, image_sha="22" * 32,
                                person_id=person.id)
            s.commit()
            pid, ref_id = person.id, ref.id
        r = client.delete(f"/api/people/{pid}/references/{ref_id}")
        assert r.status_code == 200, r.text
        with make_session_factory(eng)() as s:
            # cover NOT cleared — it pointed elsewhere
            assert s.get(Person, pid).cover_crop_sha == other_cover
    finally:
        _clear()


def test_delete_reference_bad_ids_404(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            person = Person(name="P"); s.add(person); s.flush()
            pid = person.id
        # unknown ref id
        assert client.delete(f"/api/people/{pid}/references/99999").status_code == 404
        # huge ids (OverflowError path)
        assert client.delete(f"/api/people/{10**40}/references/1").status_code == 404
    finally:
        _clear()
