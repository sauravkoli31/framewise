"""Task 22 — mlservice rejects oversize frames before embedding (bomb guard).

Defense-in-depth: even though the upload API caps bytes + sniffs type, the
stateless mlservice must reject a decoded frame that exceeds MAX_REFERENCE_PIXELS
/ MAX_REFERENCE_SIDE rather than feeding a giant array into the model (OOM). The
caps are SHARED with `faces.reference`. We monkeypatch `cv2.imdecode` so no real
image bytes are needed — the returned ndarray shape drives the check.
"""
import numpy as np
from fastapi.testclient import TestClient

import framewise.faces.pipeline as P
import framewise.mlservice.app as mlapp
from framewise.faces import reference
from framewise.mlservice import create_app

TOKEN = "test-token"


def _client(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", TOKEN)
    return TestClient(create_app(), raise_server_exceptions=False)


def _ok_face():
    from framewise.contracts.enums import QualityFlag
    from framewise.faces.pipeline import FaceResult
    return FaceResult(
        bbox=np.array([1, 2, 3, 4], np.float32), det_score=0.9,
        landmarks=np.zeros((5, 2), np.float32),
        aligned=np.zeros((112, 112, 3), np.uint8),
        embedding=(np.arange(512, dtype=np.float32) / 100.0),
        flags=QualityFlag(0))


def test_oversize_side_frame_rejected(monkeypatch):
    """A decoded frame wider than MAX_REFERENCE_SIDE is rejected, not embedded."""
    too_wide = reference.MAX_REFERENCE_SIDE + 1
    fake_img = np.zeros((2, too_wide, 3), np.uint8)
    monkeypatch.setattr(mlapp.cv2, "imdecode", lambda *a, **k: fake_img)

    # if the cap fails open, process_frames would be invoked — fail loudly here.
    def _boom(images):
        raise AssertionError("process_frames must not run on an oversize frame")
    monkeypatch.setattr(P, "process_frames", _boom)

    c = _client(monkeypatch)
    files = [("frames", ("big.jpg", b"\xff\xd8fake", "image/jpeg"))]
    r = c.post("/v1/process-frames", files=files,
               headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code in (400, 413), r.text
    blob = str(r.json())
    assert "/Users/" not in blob and "Traceback" not in blob


def test_oversize_pixels_frame_rejected(monkeypatch):
    """A frame within side bounds but exceeding MAX_REFERENCE_PIXELS is rejected."""
    # side under the per-dimension cap, but H*W over the pixel cap.
    side = reference.MAX_REFERENCE_SIDE
    h = reference.MAX_REFERENCE_PIXELS // side + 1
    # keep h under the side cap so only the pixel-area check can trip
    if h >= side:
        h = side - 1
        side = reference.MAX_REFERENCE_PIXELS // h + 1  # force area over the cap
    fake_img = np.zeros((h, side, 3), np.uint8)
    assert h * side > reference.MAX_REFERENCE_PIXELS
    monkeypatch.setattr(mlapp.cv2, "imdecode", lambda *a, **k: fake_img)
    monkeypatch.setattr(P, "process_frames",
                        lambda images: (_ for _ in ()).throw(
                            AssertionError("must not embed an oversize frame")))

    c = _client(monkeypatch)
    files = [("frames", ("big.jpg", b"\xff\xd8fake", "image/jpeg"))]
    r = c.post("/v1/process-frames", files=files,
               headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code in (400, 413), r.text


def test_oversize_bytes_frame_rejected_before_decode(monkeypatch):
    """FIX 4: a raw part whose byte length exceeds MAX_REFERENCE_BYTES is rejected
    BEFORE cv2.imdecode runs (byte-before-decode ordering, mirroring the API).
    cv2.imdecode must never be called for the oversize part."""
    # imdecode must NOT be invoked on the oversize part — fail loudly if it is.
    monkeypatch.setattr(
        mlapp.cv2, "imdecode",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("imdecode must not run on an oversize raw part")))
    monkeypatch.setattr(P, "process_frames",
                        lambda images: (_ for _ in ()).throw(
                            AssertionError("must not embed an oversize frame")))

    c = _client(monkeypatch)
    big = b"\xff\xd8" + b"\x00" * (reference.MAX_REFERENCE_BYTES + 1)
    files = [("frames", ("big.jpg", big, "image/jpeg"))]
    r = c.post("/v1/process-frames", files=files,
               headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code in (400, 413), r.text
    blob = str(r.json())
    assert "/Users/" not in blob and "Traceback" not in blob


def _png_header_declaring(w: int, h: int) -> bytes:
    """Tiny (~66-byte) PIL-parseable PNG whose IHDR declares (w x h) without
    allocating the pixels — a decompression bomb the header reveals pre-decode."""
    import struct
    import zlib

    def _chunk(cid: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + cid + data
                + struct.pack(">I", zlib.crc32(cid + data) & 0xFFFFFFFF))

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = _chunk(b"IDAT", zlib.compress(b"\x00"))
    return sig + _chunk(b"IHDR", ihdr) + idat + _chunk(b"IEND", b"")


def test_bomb_header_rejected_before_decode(monkeypatch):
    """A tiny frame whose PNG header declares dims over the caps is rejected
    BEFORE cv2.imdecode runs (pre-decode bomb guard). imdecode is spied to blow
    up if reached, proving the giant array is never allocated."""
    monkeypatch.setattr(
        mlapp.cv2, "imdecode",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("imdecode must not run on an over-cap header")))
    monkeypatch.setattr(P, "process_frames",
                        lambda images: (_ for _ in ()).throw(
                            AssertionError("must not embed an over-cap frame")))

    c = _client(monkeypatch)
    bomb = _png_header_declaring(50_000, 50_000)  # 2.5e9 px, ~66 bytes
    assert len(bomb) < 4096
    files = [("frames", ("bomb.png", bomb, "image/png"))]
    r = c.post("/v1/process-frames", files=files,
               headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code in (400, 413), r.text
    blob = str(r.json())
    assert "/Users/" not in blob and "Traceback" not in blob


def test_within_byte_cap_frame_still_processed(monkeypatch):
    """A small raw part under the byte cap is decoded + embedded as before."""
    fake_img = np.zeros((8, 8, 3), np.uint8)
    monkeypatch.setattr(mlapp.cv2, "imdecode", lambda *a, **k: fake_img)
    monkeypatch.setattr(P, "get_model", lambda model_root: object())
    monkeypatch.setattr(P, "process_frames",
                        lambda images, model=None: [[_ok_face()]])

    c = _client(monkeypatch)
    files = [("frames", ("ok.jpg", b"\xff\xd8fake", "image/jpeg"))]
    r = c.post("/v1/process-frames", files=files,
               headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200, r.text
    assert len(r.json()[0]["faces"]) == 1


def test_within_bounds_frame_still_processed(monkeypatch):
    """A small in-bounds frame is decoded + embedded as before (cap doesn't fire)."""
    fake_img = np.zeros((8, 8, 3), np.uint8)
    monkeypatch.setattr(mlapp.cv2, "imdecode", lambda *a, **k: fake_img)
    monkeypatch.setattr(P, "get_model", lambda model_root: object())
    monkeypatch.setattr(P, "process_frames",
                        lambda images, model=None: [[_ok_face()]])

    c = _client(monkeypatch)
    files = [("frames", ("ok.jpg", b"\xff\xd8fake", "image/jpeg"))]
    r = c.post("/v1/process-frames", files=files,
               headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(data) == 1 and len(data[0]["faces"]) == 1
