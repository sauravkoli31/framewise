"""Task 16 — POST /people/references upload endpoint.

Streamed size cap + magic-byte sniff + pending-temp write + enqueue. The
PRODUCTION path must NOT decode — it only sniffs + streams. PIL is used HERE
(test only) to mint a tiny valid JPEG byte string.
"""
import io

from sqlalchemy import select

from framewise.db.models import PersonReference, Job
from framewise.db.session import make_session_factory
from framewise.media import reference_store

from ._helpers import make_client


def _tiny_jpeg() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (123, 200, 50)).save(buf, format="JPEG")
    return buf.getvalue()


def _no_leak(body: dict) -> None:
    """No stack trace / absolute path in an error body."""
    blob = str(body)
    assert "Traceback" not in blob
    assert "/Users/" not in blob and "/var/" not in blob and "site-packages" not in blob


def test_upload_happy(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        jpg = _tiny_jpeg()
        r = client.post("/api/people/references",
                        files={"file": ("ref.jpg", jpg, "image/jpeg")},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["status"] == "pending"
        ref_id = data["reference_id"]
        with make_session_factory(eng)() as s:
            row = s.get(PersonReference, ref_id)
            assert row is not None and row.status == "pending"
            jobs = s.scalars(select(Job).where(Job.type == "embed_reference")).all()
            assert len(jobs) == 1
            import json as _json
            assert _json.loads(jobs[0].payload) == {"reference_id": ref_id}
        # pending temp written with the validated bytes
        assert reference_store.read_pending(tmp_path / "data", ref_id) == jpg
    finally:
        get_engine_clear()


def test_upload_bad_type_415(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/people/references",
                        files={"file": ("note.txt", b"hello, this is not an image", "text/plain")},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 415
        body = r.json()
        assert body["ok"] is False and body["error"]["code"] == "bad_type"
        _no_leak(body)
        # no orphan row, no orphan temp
        with make_session_factory(eng)() as s:
            assert s.scalars(select(PersonReference)).all() == []
            assert s.scalars(select(Job)).all() == []
        assert not (tmp_path / "data" / "pending_refs").exists() or \
            list((tmp_path / "data" / "pending_refs").iterdir()) == []
    finally:
        get_engine_clear()


def test_upload_too_large_413(monkeypatch, tmp_path):
    # Shrink the cap the handler reads so we don't have to push 15MB.
    import framewise.faces.reference as refmod
    monkeypatch.setattr(refmod, "MAX_REFERENCE_BYTES", 256)
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        big = _tiny_jpeg() + b"\x00" * 4096  # well past 256 bytes
        r = client.post("/api/people/references",
                        files={"file": ("big.jpg", big, "image/jpeg")},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 413
        body = r.json()
        assert body["ok"] is False and body["error"]["code"] == "too_large"
        _no_leak(body)
        with make_session_factory(eng)() as s:
            assert s.scalars(select(PersonReference)).all() == []
            assert s.scalars(select(Job)).all() == []
    finally:
        get_engine_clear()


def test_upload_too_large_streamed_413(monkeypatch, tmp_path):
    """The streamed byte-counter (not the Content-Length early reject) must catch
    an over-cap body. We spoof a small Content-Length so the early check passes
    and the running-total guard is the load-bearing reject."""
    import framewise.faces.reference as refmod
    monkeypatch.setattr(refmod, "MAX_REFERENCE_BYTES", 256)
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        boundary = "----refboundary"
        big_field = _tiny_jpeg() + b"\x00" * 8192
        body = (f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="file"; filename="big.jpg"\r\n'
                "Content-Type: image/jpeg\r\n\r\n").encode() + big_field + \
            (f"\r\n--{boundary}--\r\n").encode()
        r = client.post(
            "/api/people/references",
            content=body,
            headers={"origin": "http://localhost",
                     "content-type": f"multipart/form-data; boundary={boundary}",
                     # spoof a tiny declared length so the early reject is skipped
                     "content-length": "10"})
        assert r.status_code == 413, r.text
        assert r.json()["error"]["code"] == "too_large"
        with make_session_factory(eng)() as s:
            assert s.scalars(select(PersonReference)).all() == []
            assert s.scalars(select(Job)).all() == []
    finally:
        get_engine_clear()


def get_engine_clear():
    from framewise.api.deps import get_engine
    get_engine.cache_clear()


def test_upload_missing_content_type_400(monkeypatch, tmp_path):
    """A body-less POST (no Content-Type at all) must map to bad_request 400 —
    starlette's multipart parser raises a bare KeyError that used to 500."""
    from ._helpers import make_client
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/people/references",
                        headers={"origin": "http://localhost"})
        assert r.status_code == 400, r.text
        assert r.json()["error"]["code"] == "bad_request"
    finally:
        get_engine_clear()
