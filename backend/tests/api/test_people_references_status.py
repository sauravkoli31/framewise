"""Task 17 — GET /people/references/{id} status poll."""
from framewise.db.models import PersonReference
from framewise.db.session import make_session_factory

from ._helpers import make_client


def _add_ref(eng, **kw) -> int:
    with make_session_factory(eng)() as s:
        ref = PersonReference(**kw)
        s.add(ref)
        s.commit()
        return ref.id


def test_status_pending(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        rid = _add_ref(eng, status="pending")
        r = client.get(f"/api/people/references/{rid}")
        assert r.status_code == 200
        data = r.json()["data"]
        assert data["status"] == "pending"
    finally:
        _clear()


def test_status_ready_includes_fields(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        rid = _add_ref(eng, status="ready", crop_sha="ab" * 32, det_score=0.91,
                       quality_flags=0, faces_detected=1)
        r = client.get(f"/api/people/references/{rid}")
        assert r.status_code == 200
        data = r.json()["data"]
        assert data["status"] == "ready"
        assert data["crop_sha"] == "ab" * 32
        assert data["det_score"] == 0.91
        assert data["faces_detected"] == 1
        assert data["quality_flags"] == 0
    finally:
        _clear()


def test_status_unknown_id_404(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        r = client.get("/api/people/references/99999")
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"
    finally:
        _clear()


def test_status_huge_id_404(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        r = client.get(f"/api/people/references/{10**40}")
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"
    finally:
        _clear()


def _clear():
    from framewise.api.deps import get_engine
    get_engine.cache_clear()
