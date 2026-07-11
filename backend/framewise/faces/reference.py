"""Pure helpers for reference-image processing.

No ML deps (no cv2, insightface, onnxruntime, sklearn) — this module sits on
the API import path and must boot without the [ml] extra installed.
"""
from __future__ import annotations

import io
from typing import TYPE_CHECKING

from framewise.contracts.enums import QualityFlag
from framewise.faces.cluster_config import REF_FLOOR, REF_LIKELY, REF_STRONG

if TYPE_CHECKING:
    from framewise.faces.pipeline import FaceResult

# ---------------------------------------------------------------------------
# Image upload limits
# ---------------------------------------------------------------------------
MAX_REFERENCE_BYTES = 15 * 1024 * 1024   # 15 MiB
MAX_REFERENCE_PIXELS = 50_000_000        # 50 MP
MAX_REFERENCE_SIDE = 8192               # pixels per dimension

# ---------------------------------------------------------------------------
# Magic-byte sniffing — no PIL/cv2
# ---------------------------------------------------------------------------
_JPEG_MAGIC = bytes([0xFF, 0xD8, 0xFF])
_PNG_MAGIC = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])


def sniff_image_kind(head: bytes) -> str | None:
    """Detect image type from the first bytes of a file.

    Returns ``"jpeg"``, ``"png"``, or ``None`` for unrecognised / too-short.
    Pure Python stdlib — no PIL, no cv2.
    """
    if len(head) >= len(_PNG_MAGIC) and head[: len(_PNG_MAGIC)] == _PNG_MAGIC:
        return "png"
    if len(head) >= len(_JPEG_MAGIC) and head[: len(_JPEG_MAGIC)] == _JPEG_MAGIC:
        return "jpeg"
    return None


# ---------------------------------------------------------------------------
# Pre-decode dimension probe (decompression-bomb guard)
# ---------------------------------------------------------------------------

def probe_image_dims(raw: bytes) -> tuple[int, int] | None:
    """Read an image's *declared* ``(width, height)`` from its header.

    ``PIL.Image.open`` parses only the container header (PNG ``IHDR`` / JPEG
    ``SOF``) so ``.size`` is available WITHOUT decoding the pixel data. This lets
    callers reject a decompression bomb — a tiny highly-compressible file whose
    header declares billions of pixels — *before* the expensive ``cv2.imdecode``
    allocates ``height * width * 3`` bytes and OOM-kills the process.

    Returns ``(width, height)`` on success, or ``None`` when the bytes are not a
    parseable image (truncated / garbage / unsupported format) — mirroring the
    "undecodable" outcome callers already produce when ``cv2.imdecode`` returns
    ``None``. The caller applies the pixel/side caps to the returned dims and is
    responsible for the "too large" failure path, so the guard against huge
    *declared* sizes is disabled here just long enough to read ``.size`` (we
    never call ``.load()``, so no giant array is ever allocated).

    PIL is imported lazily so this module stays import-light on the ml-free API
    path (``pillow`` is a core dependency; the import is cheap but deferred).
    """
    from PIL import Image  # lazy — keep the reference core importable & light

    prev = Image.MAX_IMAGE_PIXELS
    # Disable PIL's own bomb guard for the header read only: a huge declared size
    # otherwise raises DecompressionBombError during open(), which we would have
    # to map to "undecodable" and would lose the distinct "too large" outcome.
    Image.MAX_IMAGE_PIXELS = None
    try:
        with Image.open(io.BytesIO(raw)) as im:
            w, h = im.size
        return int(w), int(h)
    except Exception:  # noqa: BLE001 - any parse failure == undecodable image
        return None
    finally:
        Image.MAX_IMAGE_PIXELS = prev


# ---------------------------------------------------------------------------
# Best-face selection
# ---------------------------------------------------------------------------

def pick_best_face(faces: "list[FaceResult]") -> "FaceResult | None":
    """Pick the most suitable face from a list of detected faces.

    Strategy:
    1. Prefer faces where ``quality_flags == 0`` (no quality issues).
    2. If no such face exists, fall back to the full list (never discard all).
    3. Within the chosen pool, pick the face with the largest bounding-box
       area; ties are broken by the highest ``det_score``.

    Returns ``None`` only when *faces* is empty.
    """
    if not faces:
        return None

    good = [f for f in faces if f.flags == QualityFlag.NONE]
    pool = good if good else faces

    def _key(f: "FaceResult"):
        x1, y1, x2, y2 = float(f.bbox[0]), float(f.bbox[1]), float(f.bbox[2]), float(f.bbox[3])
        area = (x2 - x1) * (y2 - y1)
        return (area, f.det_score)

    return max(pool, key=_key)


# ---------------------------------------------------------------------------
# Score → tier label
# ---------------------------------------------------------------------------

def tier_for_score(score: float) -> str | None:
    """Map a cosine similarity score to a tier string.

    Tiers use the ref-specific thresholds from ``cluster_config``:
    - ``"strong"``   : score >= REF_STRONG (0.45)
    - ``"likely"``   : score >= REF_LIKELY (0.38)
    - ``"possible"`` : score >= REF_FLOOR  (0.32)
    - ``None``       : below REF_FLOOR
    """
    if score >= REF_STRONG:
        return "strong"
    if score >= REF_LIKELY:
        return "likely"
    if score >= REF_FLOOR:
        return "possible"
    return None
