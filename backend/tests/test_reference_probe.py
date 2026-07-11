"""Unit tests for ``faces.reference.probe_image_dims`` — the pre-decode header
probe that underpins the decompression-bomb guard (GH #28).

The probe reads an image's *declared* dimensions from its header (PNG IHDR /
JPEG SOF) WITHOUT decoding pixels, so callers can reject an over-cap image
before ``cv2.imdecode`` allocates ``h*w*3`` bytes. This module is on the ml-free
API path, so these tests import only PIL (a core dep) + stdlib — no cv2.
"""
import io
import struct
import zlib

from PIL import Image

from framewise.faces import reference
from framewise.faces.reference import probe_image_dims


def _png_header_declaring(w: int, h: int) -> bytes:
    """Tiny (~66-byte) PIL-parseable PNG declaring (w x h) in its IHDR."""
    def _chunk(cid: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + cid + data
                + struct.pack(">I", zlib.crc32(cid + data) & 0xFFFFFFFF))

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # 8-bit RGB
    idat = _chunk(b"IDAT", zlib.compress(b"\x00"))
    return sig + _chunk(b"IHDR", ihdr) + idat + _chunk(b"IEND", b"")


def _real_png(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


def test_probe_reads_real_image_dims():
    assert probe_image_dims(_real_png(37, 19)) == (37, 19)


def test_probe_reads_huge_declared_dims_without_decoding():
    """A bomb header returns its declared size (so the caller can reject it as
    'too large') and does NOT raise, even with PIL's own bomb guard set low."""
    prev = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = reference.MAX_REFERENCE_PIXELS
    try:
        dims = probe_image_dims(_png_header_declaring(50_000, 50_000))
    finally:
        # probe must restore the global it borrowed.
        assert Image.MAX_IMAGE_PIXELS == reference.MAX_REFERENCE_PIXELS
        Image.MAX_IMAGE_PIXELS = prev
    assert dims == (50_000, 50_000)
    w, h = dims
    assert w * h > reference.MAX_REFERENCE_PIXELS
    assert max(w, h) > reference.MAX_REFERENCE_SIDE


def test_probe_returns_none_for_garbage():
    assert probe_image_dims(b"not-an-image-at-all") is None


def test_probe_returns_none_for_empty():
    assert probe_image_dims(b"") is None


def test_probe_returns_none_for_truncated_header():
    # Valid PNG signature but a cut-off IHDR — unparseable.
    assert probe_image_dims(b"\x89PNG\r\n\x1a\n\x00\x00") is None
