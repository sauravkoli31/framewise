"""Task 2 (BE-2) — reference-photo detection-confidence gate + bbox/dims capture.

Tests that embed_reference:
  - rejects a face whose det_score is below ref_det_threshold (→ status='failed',
    failure_reason='low_confidence')
  - accepts a face above the threshold and stores bbox + image_w/image_h

Uses a FAKE backend (no real ML): monkeypatch reference_handler._resolve_backend.
cv2 is used only to encode the synthetic fixture image (same as test_embed_reference.py).
"""
from __future__ import annotations

import json
import os

import numpy as np

import framewise.faces.reference_handler as RH
from framewise.contracts.enums import QualityFlag
from framewise.db.models import Base, PersonReference
from framewise.db.session import make_engine, make_session_factory


# ---------------------------------------------------------------------------
# Fake face + backend
# ---------------------------------------------------------------------------

class _FakeFace:
    """Minimal face stub mirroring FaceResult attributes the handler touches."""

    def __init__(self, det_score: float, bbox, emb: np.ndarray):
        self.det_score = float(det_score)
        self.bbox = np.asarray(bbox, dtype=np.float32)
        self.embedding = emb
        self.aligned = np.full((112, 112, 3), 128, dtype=np.uint8)
        self.quality_flags = 0
        self.flags = QualityFlag.NONE


class _FakeBackend:
    """Returns a fixed face list for every call to process_frames."""

    def __init__(self, faces):
        self._faces = faces

    def process_frames(self, images):
        return [list(self._faces) for _ in images]


# ---------------------------------------------------------------------------
# Shared fixtures / helpers
# ---------------------------------------------------------------------------

def _unit_emb(seed: int = 0) -> np.ndarray:
    from framewise.contracts.embeddings import l2_normalize
    rng = np.random.default_rng(seed)
    return l2_normalize(rng.normal(size=512).astype(np.float32))


def _setup(tmp_path):
    data = tmp_path / "data"
    (data / "pending_refs").mkdir(parents=True)
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    return data, eng, Session


def _write_pending_jpeg(data, reference_id: int, height: int = 480, width: int = 640):
    """Encode a solid-colour image as JPEG and write it to the pending path."""
    import cv2

    img = np.full((height, width, 3), 100, dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    path = data / "pending_refs" / str(reference_id)
    path.write_bytes(buf.tobytes())
    return path


def _run(eng, reference_id):
    with eng.connect() as conn:
        RH.embed_reference({"reference_id": reference_id},
                           {"conn": conn, "job_id": 99})


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestDetectionGate:
    """Confidence gate: det_score below ref_det_threshold → low_confidence."""

    def test_low_confidence_sets_failed_status(self, tmp_path, monkeypatch):
        """A face with det_score=0.5 (below the 0.80 gate) must fail."""
        data, eng, Session = _setup(tmp_path)
        monkeypatch.setattr(RH, "DATA_DIR", data)

        face = _FakeFace(det_score=0.5, bbox=[10, 20, 110, 140], emb=_unit_emb())
        monkeypatch.setattr(RH, "_resolve_backend",
                            lambda conn: _FakeBackend([face]))

        with Session() as s:
            ref = PersonReference(status="pending")
            s.add(ref)
            s.commit()
            ref_id = ref.id

        _write_pending_jpeg(data, ref_id)
        _run(eng, ref_id)

        with Session() as s:
            ref = s.get(PersonReference, ref_id)
            assert ref.status == "failed"
            assert ref.failure_reason == "low_confidence"
            assert ref.embedding is None

    def test_high_confidence_stores_bbox_and_dims(self, tmp_path, monkeypatch):
        """A face with det_score=0.92 (above 0.80) must succeed and store bbox/dims."""
        data, eng, Session = _setup(tmp_path)
        monkeypatch.setattr(RH, "DATA_DIR", data)

        bbox = [10.0, 20.0, 110.0, 140.0]
        emb = _unit_emb(7)
        face = _FakeFace(det_score=0.92, bbox=bbox, emb=emb)
        monkeypatch.setattr(RH, "_resolve_backend",
                            lambda conn: _FakeBackend([face]))

        with Session() as s:
            ref = PersonReference(status="pending")
            s.add(ref)
            s.commit()
            ref_id = ref.id

        # 480 rows × 640 cols → image_h=480, image_w=640
        _write_pending_jpeg(data, ref_id, height=480, width=640)
        _run(eng, ref_id)

        with Session() as s:
            ref = s.get(PersonReference, ref_id)
            assert ref.status == "ready"
            assert ref.failure_reason is None
            assert json.loads(ref.bbox) == [10.0, 20.0, 110.0, 140.0]
            assert ref.image_w == 640
            assert ref.image_h == 480
