"""Shared wire schema for the remote-ML ``/v1/process-frames`` contract.

ONE definition of the process-frames response shape, used by BOTH sides of the
network boundary: the server (``framewise.mlservice.app``) encodes its response
through it, and the client (``framewise.faces.inference.RemoteBackend``) decodes
the response through it. Before this module the shape was hand-built on one side
and hand-parsed on the other with nothing pinning them together — a field rename
broke remote inference at runtime with a bare ``KeyError``. Now a rename breaks a
test instead.

Import-light by design (it is a low contracts-layer module): only base64 +
pydantic + numpy + the sibling embedding/enum contracts. It deliberately never
imports cv2 / insightface / torch, so JPEG (de)coding of the aligned crop stays
on the callers (which already hold cv2); this module handles only the base64 and
embedding pack/unpack conversions. ``wire_to_face`` builds the internal
``FaceResult`` via a lazily-imported symbol so importing this module never drags
in the heavy face pipeline.
"""
from __future__ import annotations

import base64
from typing import TYPE_CHECKING

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from framewise.contracts.embeddings import pack_embedding, unpack_embedding
from framewise.contracts.enums import QualityFlag

if TYPE_CHECKING:
    from framewise.faces.pipeline import FaceResult


class WireFace(BaseModel):
    """One detected + embedded face as it crosses the wire.

    JSON keys are byte-identical to the legacy hand-built dict: ``bbox``,
    ``det_score``, ``landmarks``, ``flags``, ``embedding``, ``aligned_crop`` (in
    that order). The two base64 string fields carry a ``_b64`` suffix on their
    python attribute names to flag the encoding; the pydantic aliases keep the
    wire keys unchanged. ``populate_by_name`` lets callers construct by attribute
    name while validation still accepts the wire (alias) keys.
    """
    model_config = ConfigDict(populate_by_name=True)

    bbox: list[float]
    det_score: float
    landmarks: list[list[float]]
    flags: int
    embedding_b64: str = Field(alias="embedding")
    aligned_crop_b64: str = Field(alias="aligned_crop")


class WireFrame(BaseModel):
    """One input frame's results: its index plus the faces found in it. Matches
    the legacy envelope ``{"frame_index": i, "faces": [...]}``."""
    frame_index: int
    faces: list[WireFace]


def face_to_wire(face, aligned_jpeg: bytes) -> WireFace:
    """Encode a ``FaceResult``-like ``face`` plus its already-JPEG-encoded
    aligned crop into a :class:`WireFace`.

    Mirrors the legacy ``_face_json`` encoding exactly: ``bbox`` / ``landmarks``
    as python floats, ``flags`` as ``int``, ``embedding`` as
    ``base64(pack_embedding(...))``, ``aligned_crop`` as ``base64(jpeg-bytes)``.
    Passing ``b""`` (a failed ``cv2.imencode`` on the caller's side) yields
    ``""`` — identical to the old behavior.
    """
    return WireFace(
        bbox=[float(x) for x in face.bbox],
        det_score=float(face.det_score),
        landmarks=[[float(x) for x in pt] for pt in face.landmarks],
        flags=int(face.flags),
        embedding_b64=base64.b64encode(pack_embedding(face.embedding)).decode(),
        aligned_crop_b64=base64.b64encode(aligned_jpeg).decode(),
    )


def frame_to_wire_dict(frame_index: int, faces) -> dict:
    """Build ONE process-frames response envelope as a JSON-ready dict keyed
    exactly like the legacy endpoint. ``faces`` is an iterable of
    ``(FaceResult-like, aligned_jpeg-bytes)`` pairs."""
    frame = WireFrame(
        frame_index=frame_index,
        faces=[face_to_wire(face, jpeg) for face, jpeg in faces],
    )
    return frame.model_dump(by_alias=True)


def decode_aligned_jpeg(wire: WireFace) -> bytes:
    """Return the raw JPEG bytes of the aligned crop (base64-decoded). The
    caller ``cv2.imdecode``s these — this low layer stays cv2-free."""
    return base64.b64decode(wire.aligned_crop_b64)


def wire_to_face(wire: WireFace, aligned: np.ndarray) -> "FaceResult":
    """Decode a :class:`WireFace` back into the internal ``FaceResult``.

    ``aligned`` is the already-``cv2.imdecode``d crop: JPEG decode needs cv2,
    which this contracts layer must not import, so the caller passes the decoded
    ndarray (use :func:`decode_aligned_jpeg` to get its JPEG bytes first).
    ``FaceResult`` is imported lazily so importing this module never pulls in the
    heavy face pipeline.
    """
    from framewise.faces.pipeline import FaceResult

    return FaceResult(
        bbox=np.asarray(wire.bbox, np.float32),
        det_score=float(wire.det_score),
        landmarks=np.asarray(wire.landmarks, np.float32),
        aligned=aligned,
        embedding=unpack_embedding(base64.b64decode(wire.embedding_b64)),
        flags=QualityFlag(int(wire.flags)),
    )
