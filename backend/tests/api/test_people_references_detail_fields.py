"""BE-5: GET /people/references/{id} — bbox/dims/image_sha fields."""
from __future__ import annotations

import json

from framewise.db.models import PersonReference
from framewise.db.session import make_session_factory

from ._helpers import make_client


def _add_ref(eng, **kw) -> int:
    with make_session_factory(eng)() as s:
        ref = PersonReference(**kw)
        s.add(ref)
        s.commit()
        return ref.id


def _clear():
    from framewise.api.deps import get_engine
    get_engine.cache_clear()


def test_reference_detail_bbox_dims_image_sha(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        bbox_val = [10, 20, 100, 200]
        rid = _add_ref(
            eng,
            status="ready",
            image_sha="deadbeef" * 8,
            bbox=json.dumps(bbox_val),
            image_w=640,
            image_h=480,
            crop_sha="ab" * 32,
        )
        r = client.get(f"/api/people/references/{rid}")
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["image_sha"] == "deadbeef" * 8
        assert data["bbox"] == bbox_val
        assert data["image_w"] == 640
        assert data["image_h"] == 480
    finally:
        _clear()


def test_reference_detail_bbox_none(monkeypatch, tmp_path):
    """A reference with no bbox/dims still works — fields are null."""
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        rid = _add_ref(eng, status="ready")
        r = client.get(f"/api/people/references/{rid}")
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["bbox"] is None
        assert data["image_sha"] is None
        assert data["image_w"] is None
        assert data["image_h"] is None
    finally:
        _clear()
