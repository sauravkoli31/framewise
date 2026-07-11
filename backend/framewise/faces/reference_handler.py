"""EMBED_REFERENCE job handler — the ML half of reference-image search.

Reads the pending upload bytes for a ``PersonReference`` row, decodes the image
(enforcing decompression-bomb / dimension caps BEFORE any embed), runs the
configured inference backend over the single frame, picks the best face, and on
success writes the REFERENCE + CROP artifacts and finalizes the row to
``status='ready'``.

ML purity: cv2 (and any PIL use) is imported LAZILY inside the handler body, so
this module stays importable on ML-free paths. ``faces/reference.py`` (caps +
``pick_best_face``) is pure and safe to import at module top.

Failure modes set ``status='failed'`` + a ``failure_reason``:
  - ``decode_failed``     — bytes missing or undecodable
  - ``too_large_pixels``  — decoded dims exceed the caps (never embedded)
  - ``no_face``           — backend returned no faces
A ``RemoteUnavailable`` is NOT swallowed: it propagates so the worker loop
releases the job unpenalized and the row stays ``pending`` (resumable).

Registered on import; the worker launcher imports this module so ``@register``
runs. ``DATA_DIR`` is read from settings at import time; tests monkeypatch it.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from sqlalchemy.orm import Session

from framewise.config import get_settings
from framewise.contracts.embeddings import l2_normalize, pack_embedding
from framewise.contracts.enums import JobType
from framewise.contracts.paths import ArtifactKind
from framewise.db.models import PersonReference
from framewise.faces.reference import (MAX_REFERENCE_PIXELS, MAX_REFERENCE_SIDE,
                                       pick_best_face, probe_image_dims)
from framewise.jobs.logs import log_event
from framewise.media import reference_store
from framewise.media.artifacts import save_image_bytes
from framewise.worker.registry import register

DATA_DIR: Path = get_settings().data_dir


def _resolve_backend(conn):
    """Inference-backend seam (mirrors detect_faces' backend resolution).

    Resolves the configured Local/Remote backend from DB config on a session
    bound to the worker connection. Tests monkeypatch this module attribute to
    inject a fake backend, so no real ML is needed.
    """
    from framewise.faces.backends import resolve_backend
    return resolve_backend(Session(bind=conn))


def _fail(s: Session, ref: PersonReference, reason: str, *, faces_detected: int | None = None) -> None:
    ref.status = "failed"
    ref.failure_reason = reason
    if faces_detected is not None:
        ref.faces_detected = faces_detected


@register(JobType.EMBED_REFERENCE)
def embed_reference(payload: dict, ctx: dict) -> None:
    # cv2 only here (lazy) so the module stays importable without the [ml] extra.
    import cv2

    # Defensive: if PIL is ever pulled in transitively, cap its bomb guard too.
    try:  # pragma: no cover - PIL not a hard dep on this path
        from PIL import Image as _PILImage
        _PILImage.MAX_IMAGE_PIXELS = MAX_REFERENCE_PIXELS
    except Exception:  # noqa: BLE001
        pass

    conn = ctx["conn"]
    reference_id = int(payload["reference_id"])

    with Session(bind=conn) as s:
        ref = s.get(PersonReference, reference_id)
        if ref is None:
            # Row was deleted (e.g. reaped) before the job ran — nothing to do.
            log_event(conn, "embed_reference", "reference row missing; skipping",
                      level="warning", job_id=ctx.get("job_id"))
            return

        raw = reference_store.read_pending(DATA_DIR, reference_id)
        if not raw:
            _fail(s, ref, "decode_failed")
            s.commit()
            log_event(conn, "embed_reference", f"ref {reference_id}: pending bytes missing -> decode_failed",
                      level="warning", job_id=ctx.get("job_id"))
            return

        # Decompression-bomb guard, BEFORE the expensive full decode: read the
        # DECLARED dimensions from the image header (PNG IHDR / JPEG SOF) and
        # reject over-cap images before cv2.imdecode ever allocates h*w*3 bytes.
        # A ~15 MiB highly-compressible PNG can decode to multiple GB, so the
        # MAX_REFERENCE_BYTES cap at the upload endpoint is NOT sufficient on its
        # own — this pre-decode pixel/side check is the load-bearing mitigation.
        dims = probe_image_dims(raw)
        if dims is None:
            # Header unparseable (truncated / garbage / unsupported): same
            # outcome as an undecodable cv2 result below.
            _fail(s, ref, "decode_failed")
            s.commit()
            log_event(conn, "embed_reference", f"ref {reference_id}: undecodable header -> decode_failed",
                      level="warning", job_id=ctx.get("job_id"))
            reference_store.delete_pending(DATA_DIR, reference_id)
            return
        dw, dh = dims
        if dw * dh > MAX_REFERENCE_PIXELS or max(dw, dh) > MAX_REFERENCE_SIDE:
            _fail(s, ref, "too_large_pixels")
            s.commit()
            log_event(conn, "embed_reference", f"ref {reference_id}: {dw}x{dh} over caps -> too_large_pixels",
                      level="warning", job_id=ctx.get("job_id"))
            reference_store.delete_pending(DATA_DIR, reference_id)
            return

        # Declared size passed the caps — now safe to allocate the decoded array.
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            _fail(s, ref, "decode_failed")
            s.commit()
            log_event(conn, "embed_reference", f"ref {reference_id}: undecodable -> decode_failed",
                      level="warning", job_id=ctx.get("job_id"))
            reference_store.delete_pending(DATA_DIR, reference_id)
            return

        # Secondary pixel-cap check on the ACTUAL decoded dims (belt-and-braces:
        # covers any format where the decoder and header disagree on size).
        h, w = int(img.shape[0]), int(img.shape[1])
        if w * h > MAX_REFERENCE_PIXELS or max(w, h) > MAX_REFERENCE_SIDE:
            _fail(s, ref, "too_large_pixels")
            s.commit()
            log_event(conn, "embed_reference", f"ref {reference_id}: {w}x{h} over caps -> too_large_pixels",
                      level="warning", job_id=ctx.get("job_id"))
            reference_store.delete_pending(DATA_DIR, reference_id)
            return

        # Embed via the configured backend. RemoteUnavailable propagates out
        # (loop releases the job; row stays pending/resumable).
        backend = _resolve_backend(conn)
        faces = backend.process_frames([img])[0]
        ref.faces_detected = len(faces)
        best = pick_best_face(faces)
        if best is None:
            _fail(s, ref, "no_face", faces_detected=0)
            s.commit()
            log_event(conn, "embed_reference", f"ref {reference_id}: no face -> failed",
                      job_id=ctx.get("job_id"))
            reference_store.delete_pending(DATA_DIR, reference_id)
            return

        # Detection-confidence gate: reject low-quality reference photos.
        # h, w already assigned above from img.shape for the pixel-cap check.
        threshold = get_settings().ref_det_threshold
        if float(best.det_score) < threshold:
            _fail(s, ref, "low_confidence", faces_detected=len(faces))
            s.commit()
            log_event(conn, "embed_reference",
                      f"ref {reference_id}: det_score {best.det_score:.3f} < {threshold:.2f} -> low_confidence",
                      level="warning", job_id=ctx.get("job_id"))
            reference_store.delete_pending(DATA_DIR, reference_id)
            return

        # Re-encode the decoded original as the REFERENCE artifact, and the
        # aligned crop as the CROP artifact (both content-addressed).
        ok_img, img_buf = cv2.imencode(".jpg", img)
        ok_crop, crop_buf = cv2.imencode(".jpg", best.aligned)
        if not (ok_img and ok_crop):
            _fail(s, ref, "encode_failed")
            s.commit()
            log_event(conn, "embed_reference", f"ref {reference_id}: jpeg re-encode failed",
                      level="error", job_id=ctx.get("job_id"))
            reference_store.delete_pending(DATA_DIR, reference_id)
            return

        image_sha = save_image_bytes(DATA_DIR, ArtifactKind.REFERENCE, img_buf.tobytes())
        crop_sha = save_image_bytes(DATA_DIR, ArtifactKind.CROP, crop_buf.tobytes())

        ref.image_sha = image_sha
        ref.crop_sha = crop_sha
        ref.bbox = json.dumps([float(x) for x in best.bbox.tolist()])
        ref.image_w = int(w)
        ref.image_h = int(h)
        ref.det_score = float(best.det_score)
        ref.quality_flags = int(best.flags)
        ref.embedding = pack_embedding(l2_normalize(best.embedding))
        ref.status = "ready"
        ref.failure_reason = None
        s.commit()

    # Delete the pending temp only after the row is durably 'ready'.
    reference_store.delete_pending(DATA_DIR, reference_id)
    log_event(conn, "embed_reference",
              f"ref {reference_id} ready: image_sha={image_sha[:12]} crop_sha={crop_sha[:12]} "
              f"faces={len(faces)} det={best.det_score:.3f} flags={int(best.flags)}",
              job_id=ctx.get("job_id"))
