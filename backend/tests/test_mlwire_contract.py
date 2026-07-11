"""Round-trip + byte-identity tests for the process-frames wire contract
(``framewise.contracts.mlwire``).

The contract centralizes a shape that used to be hand-built on the server
(``_face_json``) and hand-parsed on the client (``RemoteBackend``). These tests
pin the encoding to the LEGACY encoding by comparing against a golden dict built
here with the exact old formula, then prove a full FaceResult round-trips.
"""
import base64
import json

import cv2
import numpy as np

from framewise.contracts.embeddings import pack_embedding
from framewise.contracts.enums import QualityFlag
from framewise.contracts.mlwire import (WireFace, WireFrame, decode_aligned_jpeg,
                                        face_to_wire, frame_to_wire_dict,
                                        wire_to_face)
from framewise.faces.pipeline import FaceResult


def _sample_face() -> FaceResult:
    # A non-trivial, deterministic face: distinct bbox/landmarks/flags and a
    # patterned aligned crop so the JPEG bytes are stable and non-empty.
    aligned = (np.arange(112 * 112 * 3, dtype=np.uint8) % 255).reshape(112, 112, 3)
    return FaceResult(
        bbox=np.array([10.5, 20.0, 30.0, 44.25], np.float32),
        det_score=0.9137,
        landmarks=np.arange(10, dtype=np.float32).reshape(5, 2),
        aligned=aligned,
        embedding=(np.arange(512, dtype=np.float32) / 100.0),
        flags=QualityFlag.SMALL | QualityFlag.BLURRY,  # non-zero IntFlag
    )


def _legacy_face_json(r) -> dict:
    """The exact old ``_face_json`` body, reproduced by hand as the golden. If the
    contract ever drifts from this encoding, the equality assertions below fail."""
    ok, buf = cv2.imencode(".jpg", r.aligned)
    crop_b64 = base64.b64encode(buf.tobytes()).decode() if ok else ""
    return {
        "bbox": [float(x) for x in r.bbox],
        "det_score": float(r.det_score),
        "landmarks": [[float(x) for x in pt] for pt in r.landmarks],
        "flags": int(r.flags),
        "embedding": base64.b64encode(pack_embedding(r.embedding)).decode(),
        "aligned_crop": crop_b64,
    }


def test_face_wire_json_is_byte_identical_to_legacy():
    r = _sample_face()
    golden = _legacy_face_json(r)

    ok, buf = cv2.imencode(".jpg", r.aligned)
    wire = face_to_wire(r, buf.tobytes() if ok else b"").model_dump(by_alias=True)

    # Same keys, same order, same value encodings -> byte-identical JSON.
    assert list(wire.keys()) == list(golden.keys())
    assert wire == golden
    assert json.dumps(wire) == json.dumps(golden)


def test_frame_envelope_is_byte_identical_to_legacy():
    r = _sample_face()
    ok, buf = cv2.imencode(".jpg", r.aligned)
    jpeg = buf.tobytes() if ok else b""

    envelope = frame_to_wire_dict(3, [(r, jpeg)])
    golden = {"frame_index": 3, "faces": [_legacy_face_json(r)]}

    assert list(envelope.keys()) == ["frame_index", "faces"]
    assert envelope == golden
    assert json.dumps(envelope) == json.dumps(golden)


def test_empty_aligned_crop_encodes_to_empty_string():
    # A failed cv2.imencode (b"") must serialize to "" exactly like the old code.
    r = _sample_face()
    wire = face_to_wire(r, b"").model_dump(by_alias=True)
    assert wire["aligned_crop"] == ""


def test_round_trip_wire_to_face_preserves_fields():
    r = _sample_face()
    golden = _legacy_face_json(r)  # what the wire carries

    # Decode as a real client would: validate the wire dict, imdecode the crop,
    # rebuild the FaceResult through the contract.
    wf = WireFrame.model_validate({"frame_index": 0, "faces": [golden]}).faces[0]
    crop = cv2.imdecode(np.frombuffer(decode_aligned_jpeg(wf), np.uint8),
                        cv2.IMREAD_COLOR)
    fr = wire_to_face(wf, crop)

    assert isinstance(fr, FaceResult)
    assert list(fr.bbox) == [10.5, 20.0, 30.0, 44.25]
    assert fr.bbox.dtype == np.float32
    assert fr.det_score == float(r.det_score)
    assert np.array_equal(fr.landmarks, r.landmarks)
    # flags decode back to the exact IntFlag member (not a bare int).
    assert isinstance(fr.flags, QualityFlag)
    assert fr.flags == r.flags
    # pack/unpack of a float32[512] is exact.
    assert fr.embedding.shape == (512,)
    assert np.array_equal(fr.embedding, r.embedding)
    # Aligned crop survives as a decodable image of the original shape (JPEG is
    # lossy, so pixels are close, not identical).
    assert fr.aligned.shape == (112, 112, 3)


def test_wireface_accepts_alias_and_field_name():
    # Wire JSON uses the alias keys (embedding / aligned_crop); code may also
    # construct by the descriptive field names (embedding_b64 / aligned_crop_b64).
    by_alias = WireFace.model_validate(
        {"bbox": [1.0], "det_score": 0.5, "landmarks": [[0.0, 0.0]], "flags": 0,
         "embedding": "AA==", "aligned_crop": "BB=="})
    by_name = WireFace(bbox=[1.0], det_score=0.5, landmarks=[[0.0, 0.0]], flags=0,
                       embedding_b64="AA==", aligned_crop_b64="BB==")
    assert by_alias.embedding_b64 == by_name.embedding_b64 == "AA=="
    assert by_alias.model_dump(by_alias=True) == by_name.model_dump(by_alias=True)
