"""EMBED_REFERENCE worker handler tests.

These run with NO real ML: the inference backend is injected via the module-level
seam (``reference_handler._resolve_backend``) with a fake returning a known
``FaceResult``. cv2 is only used to write/read the small synthetic fixture image
(the handler imports cv2 lazily).
"""
import numpy as np
import pytest

import framewise.faces.reference_handler as RH
from framewise.contracts.embeddings import l2_normalize, unpack_embedding
from framewise.contracts.enums import JobType, QualityFlag
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import Base, PersonReference
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.inference import RemoteUnavailable
from framewise.faces.pipeline import FaceResult


def _unit_embedding(seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return l2_normalize(rng.normal(size=512).astype(np.float32))


def _face_result(embedding=None, flags=QualityFlag.NONE, bbox=(10, 10, 90, 90),
                 det_score=0.97) -> FaceResult:
    if embedding is None:
        embedding = _unit_embedding()
    crop = np.full((112, 112, 3), 127, dtype=np.uint8)
    return FaceResult(
        bbox=np.asarray(bbox, dtype=np.float32),
        det_score=float(det_score),
        landmarks=np.zeros((5, 2), dtype=np.float32),
        aligned=crop,
        embedding=embedding,
        flags=flags,
    )


class _FakeBackend:
    """Returns a fixed per-frame face list (no real ML)."""

    def __init__(self, frames_faces):
        self._frames_faces = frames_faces

    def process_frames(self, images):
        # One result-list per input image, in input order.
        return [list(self._frames_faces) for _ in images]


def _setup(tmp_path):
    data = tmp_path / "data"
    (data / "pending_refs").mkdir(parents=True)
    eng = make_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    return data, eng, Session


def _write_pending_image(data, reference_id: int):
    """Write a tiny valid JPEG to the pending-temp path for reference_id."""
    import cv2

    img = np.random.default_rng(1).integers(0, 255, (64, 64, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    path = data / "pending_refs" / str(reference_id)
    path.write_bytes(buf.tobytes())
    return path


def _run(eng, reference_id):
    with eng.connect() as conn:
        RH.embed_reference({"reference_id": reference_id},
                           {"conn": conn, "job_id": 1})


def test_embed_reference_ready_path(tmp_path, monkeypatch):
    data, eng, Session = _setup(tmp_path)
    monkeypatch.setattr(RH, "DATA_DIR", data)
    emb = _unit_embedding(5)
    monkeypatch.setattr(RH, "_resolve_backend",
                        lambda conn: _FakeBackend([_face_result(embedding=emb)]))

    with Session() as s:
        ref = PersonReference(status="pending")
        s.add(ref); s.commit()
        ref_id = ref.id
    pending = _write_pending_image(data, ref_id)

    _run(eng, ref_id)

    with Session() as s:
        ref = s.get(PersonReference, ref_id)
        assert ref.status == "ready"
        assert ref.failure_reason is None
        assert ref.faces_detected == 1
        assert ref.det_score == pytest.approx(0.97)
        assert ref.quality_flags == 0
        # embedding round-trips, unit-norm, and matches the injected vector
        got = unpack_embedding(ref.embedding)
        assert np.linalg.norm(got) == pytest.approx(1.0, abs=1e-5)
        assert np.allclose(got, emb, atol=1e-6)
        # both artifacts written, content-addressed
        assert ref.crop_sha and artifact_path(data, ArtifactKind.CROP, ref.crop_sha).exists()
        assert ref.image_sha and artifact_path(data, ArtifactKind.REFERENCE, ref.image_sha).exists()
    # pending temp deleted on success
    assert not pending.exists()


def test_embed_reference_no_face(tmp_path, monkeypatch):
    data, eng, Session = _setup(tmp_path)
    monkeypatch.setattr(RH, "DATA_DIR", data)
    monkeypatch.setattr(RH, "_resolve_backend", lambda conn: _FakeBackend([]))

    with Session() as s:
        ref = PersonReference(status="pending")
        s.add(ref); s.commit()
        ref_id = ref.id
    _write_pending_image(data, ref_id)

    _run(eng, ref_id)

    with Session() as s:
        ref = s.get(PersonReference, ref_id)
        assert ref.status == "failed"
        assert ref.failure_reason == "no_face"
        assert ref.embedding is None
        assert (ref.faces_detected or 0) == 0


def test_embed_reference_too_large_pixels(tmp_path, monkeypatch):
    data, eng, Session = _setup(tmp_path)
    monkeypatch.setattr(RH, "DATA_DIR", data)
    # Shrink the pixel cap so our tiny 64x64 fixture is "oversize".
    monkeypatch.setattr(RH, "MAX_REFERENCE_PIXELS", 100)
    backend_called = {"n": 0}

    def _spy(conn):
        backend_called["n"] += 1
        return _FakeBackend([_face_result()])

    monkeypatch.setattr(RH, "_resolve_backend", _spy)

    with Session() as s:
        ref = PersonReference(status="pending")
        s.add(ref); s.commit()
        ref_id = ref.id
    _write_pending_image(data, ref_id)

    _run(eng, ref_id)

    with Session() as s:
        ref = s.get(PersonReference, ref_id)
        assert ref.status == "failed"
        assert ref.failure_reason == "too_large_pixels"
        assert ref.embedding is None
    # never embedded
    assert backend_called["n"] == 0


def test_embed_reference_decode_failed(tmp_path, monkeypatch):
    data, eng, Session = _setup(tmp_path)
    monkeypatch.setattr(RH, "DATA_DIR", data)
    monkeypatch.setattr(RH, "_resolve_backend",
                        lambda conn: _FakeBackend([_face_result()]))

    with Session() as s:
        ref = PersonReference(status="pending")
        s.add(ref); s.commit()
        ref_id = ref.id
    # garbage bytes -> cv2.imdecode returns None
    (data / "pending_refs" / str(ref_id)).write_bytes(b"not-an-image")

    _run(eng, ref_id)

    with Session() as s:
        ref = s.get(PersonReference, ref_id)
        assert ref.status == "failed"
        assert ref.failure_reason == "decode_failed"


def test_embed_reference_remote_unavailable_propagates(tmp_path, monkeypatch):
    data, eng, Session = _setup(tmp_path)
    monkeypatch.setattr(RH, "DATA_DIR", data)

    class _Down:
        def process_frames(self, images):
            raise RemoteUnavailable("remote 503")

    monkeypatch.setattr(RH, "_resolve_backend", lambda conn: _Down())

    with Session() as s:
        ref = PersonReference(status="pending")
        s.add(ref); s.commit()
        ref_id = ref.id
    _write_pending_image(data, ref_id)

    with pytest.raises(RemoteUnavailable):
        _run(eng, ref_id)

    # row left untouched (resumable) — not flipped to failed
    with Session() as s:
        ref = s.get(PersonReference, ref_id)
        assert ref.status == "pending"


def test_embed_reference_encode_failed(tmp_path, monkeypatch):
    """imencode failure sets failure_reason='encode_failed' and deletes the pending temp."""
    import cv2

    data, eng, Session = _setup(tmp_path)
    monkeypatch.setattr(RH, "DATA_DIR", data)
    monkeypatch.setattr(RH, "_resolve_backend",
                        lambda conn: _FakeBackend([_face_result()]))

    with Session() as s:
        ref = PersonReference(status="pending")
        s.add(ref); s.commit()
        ref_id = ref.id
    # Write the pending image BEFORE patching imencode so the fixture write succeeds.
    pending = _write_pending_image(data, ref_id)

    # Now patch cv2.imencode to always fail (the handler imports cv2 lazily, same object).
    monkeypatch.setattr(cv2, "imencode", lambda *args, **kwargs: (False, None))

    _run(eng, ref_id)

    with Session() as s:
        ref = s.get(PersonReference, ref_id)
        assert ref.status == "failed"
        assert ref.failure_reason == "encode_failed"
        assert ref.embedding is None
    # pending temp must be deleted on this terminal-failure path
    assert not pending.exists()


def test_embed_reference_registered():
    from framewise.worker.registry import HANDLERS
    import framewise.faces.reference_handler  # noqa: F401 (ensures registration ran)
    assert JobType.EMBED_REFERENCE in HANDLERS
