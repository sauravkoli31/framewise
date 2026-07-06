"""BE-5: POST /people/searches + GET /people/searches/{id}."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from framewise.db.models import PersonReference, ReferenceSearch, Job
from framewise.db.session import make_session_factory

from ._helpers import make_client


def _add_ref(eng, **kw) -> int:
    with make_session_factory(eng)() as s:
        ref = PersonReference(**kw)
        s.add(ref)
        s.commit()
        return ref.id


def _add_person(eng, name="Alice") -> int:
    from framewise.db.models import Person
    with make_session_factory(eng)() as s:
        p = Person(name=name)
        s.add(p)
        s.commit()
        return p.id


def _clear():
    from framewise.api.deps import get_engine
    get_engine.cache_clear()


# ---------------------------------------------------------------------------
# POST /people/searches — happy path (create + enqueues a job)
# ---------------------------------------------------------------------------

def test_create_search_enqueues(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        rid = _add_ref(eng, status="ready")
        r = client.post("/api/people/searches", json={"reference_ids": [rid]})
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert "search_id" in data
        assert data["status"] == "pending"
        assert data["deduped"] is False

        # A match_reference job must exist in the DB
        with Session(eng) as s:
            job = s.query(Job).filter_by(type="match_reference").first()
            assert job is not None
            payload = json.loads(job.payload)
            assert payload["search_id"] == data["search_id"]
    finally:
        _clear()


# ---------------------------------------------------------------------------
# POST /people/searches — reject: reference not ready (409)
# ---------------------------------------------------------------------------

def test_create_search_reject_not_ready(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        rid = _add_ref(eng, status="pending")
        r = client.post("/api/people/searches", json={"reference_ids": [rid]})
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "not_ready"
    finally:
        _clear()


# ---------------------------------------------------------------------------
# POST /people/searches — reject: empty reference_ids (400)
# ---------------------------------------------------------------------------

def test_create_search_reject_empty(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/people/searches", json={"reference_ids": []})
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "bad_request"
    finally:
        _clear()


# ---------------------------------------------------------------------------
# POST /people/searches — reject: too many reference_ids (400)
# ---------------------------------------------------------------------------

def test_create_search_reject_too_many(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        # Seed 21 ready references
        rids = [_add_ref(eng, status="ready") for _ in range(21)]
        r = client.post("/api/people/searches", json={"reference_ids": rids})
        assert r.status_code == 400
        data = r.json()
        assert data["error"]["code"] == "bad_request"
        assert "20" in data["error"]["message"]
    finally:
        _clear()


# ---------------------------------------------------------------------------
# POST /people/searches — reject: unknown person_id (400)
# ---------------------------------------------------------------------------

def test_create_search_reject_unknown_person(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        rid = _add_ref(eng, status="ready")
        r = client.post("/api/people/searches",
                        json={"reference_ids": [rid], "person_id": 99999})
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "bad_request"
    finally:
        _clear()


# ---------------------------------------------------------------------------
# POST /people/searches — dedupe: same reference_ids + person_id while pending
# ---------------------------------------------------------------------------

def test_create_search_dedupe(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        rid = _add_ref(eng, status="ready")

        r1 = client.post("/api/people/searches", json={"reference_ids": [rid]})
        assert r1.status_code == 200
        d1 = r1.json()["data"]
        assert d1["deduped"] is False

        # Second call with same reference_ids — should dedupe
        r2 = client.post("/api/people/searches", json={"reference_ids": [rid]})
        assert r2.status_code == 200
        d2 = r2.json()["data"]
        assert d2["deduped"] is True
        assert d2["search_id"] == d1["search_id"]

        # Only ONE job should exist
        with Session(eng) as s:
            count = s.query(Job).filter_by(type="match_reference").count()
            assert count == 1
    finally:
        _clear()


# ---------------------------------------------------------------------------
# GET /people/searches/{id} — running with progress
# ---------------------------------------------------------------------------

def test_get_search_progress(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            search = ReferenceSearch(
                reference_ids=json.dumps([1]),
                status="running",
                scanned=5,
                total=10,
            )
            s.add(search)
            s.commit()
            sid = search.id

        r = client.get(f"/api/people/searches/{sid}")
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["status"] == "running"
        assert data["scanned"] == 5
        assert data["total"] == 10
        assert data["percent"] == 50
        assert data["result"] is None
    finally:
        _clear()


# ---------------------------------------------------------------------------
# GET /people/searches/{id} — 404
# ---------------------------------------------------------------------------

def test_get_search_not_found(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        r = client.get("/api/people/searches/99999")
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"
    finally:
        _clear()


def test_get_search_overflow_id_is_404_not_500(monkeypatch, tmp_path):
    """An id past the signed-64 bind range must map to not_found, not an
    OverflowError 500 (mirrors the other routers' s.get guards)."""
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        r = client.get(f"/api/people/searches/{2**63}")
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"
    finally:
        _clear()


# ---------------------------------------------------------------------------
# GET on the POST-only collections — 405 (contract), not a 422 from the
# /people/{person_id} int-coercion capture
# ---------------------------------------------------------------------------

def test_get_on_post_only_collections_is_405(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        for path in ("/api/people/references", "/api/people/searches"):
            r = client.get(path)
            assert r.status_code == 405, f"{path}: {r.status_code} {r.text}"
            assert r.headers.get("allow") == "POST"
    finally:
        _clear()


def test_create_search_out_of_range_ids_400_not_500(monkeypatch, tmp_path):
    """reference_ids / person_id past the signed-64 bind range can't exist —
    they must map to the existing bad_request 400s, not an OverflowError 500."""
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        r = client.post("/api/people/searches", json={"reference_ids": [2**64]})
        assert r.status_code == 400, r.text
        assert r.json()["error"]["code"] == "bad_request"
        rid = _add_ref(eng, status="ready")
        r = client.post("/api/people/searches",
                        json={"reference_ids": [rid], "person_id": 2**64})
        assert r.status_code == 400, r.text
        assert r.json()["error"]["code"] == "bad_request"
    finally:
        _clear()
