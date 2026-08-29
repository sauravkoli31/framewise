"""Task 20 — GET /people/{id} detail + cover-override resolution in /people list.

- Detail returns METADATA ONLY: id, name, cover_crop_sha, references[], video_count
  (distinct videos among the person's non-ignored faces). 404 on bad id.
- The /people list cover resolution prefers Person.cover_crop_sha, else falls back
  to cover_face_id → Face.crop_sha, batched (no N+1). A mixed set (one override,
  one fallback) returns the right cover for each.
"""
from framewise.db.models import (DetectionFrame, Face, Person, PersonReference,
                                 Source, Video)
from framewise.db.session import make_session_factory

from ._helpers import make_client


def _clear():
    from framewise.api.deps import get_engine
    get_engine.cache_clear()


def _setup(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
    v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2)
    s.flush()
    fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a" * 64); s.add(fr1)
    fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b" * 64); s.add(fr2)
    s.flush()
    return v1, v2, fr1, fr2


def test_person_detail_metadata(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            v1, v2, fr1, fr2 = _setup(s)
            p = Person(name="Mom", cover_crop_sha="cc" * 32); s.add(p); s.flush()
            # 3 faces across 2 distinct videos (one ignored, excluded from count)
            s.add(Face(video_id=v1.id, frame_id=fr1.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                       det_score=0.9, crop_sha="01" * 32, person_id=p.id))
            s.add(Face(video_id=v2.id, frame_id=fr2.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                       det_score=0.9, crop_sha="02" * 32, person_id=p.id))
            s.add(Face(video_id=v2.id, frame_id=fr2.id, det_index=1, bbox=[0.0, 0.0, 1.0, 1.0],
                       det_score=0.9, crop_sha="03" * 32, person_id=p.id, ignored=True))
            r1 = PersonReference(person_id=p.id, status="ready", crop_sha="aa" * 32,
                                 image_sha="bb" * 32)
            r2 = PersonReference(person_id=p.id, status="pending")
            s.add(r1); s.add(r2)
            s.commit()
            pid, r1_id = p.id, r1.id

        resp = client.get(f"/api/people/{pid}")
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["id"] == pid
        assert data["name"] == "Mom"
        assert data["cover_crop_sha"] == "cc" * 32
        # distinct non-ignored videos = v1, v2 -> 2
        assert data["video_count"] == 2
        # Only confirmed (locked), non-ignored faces count toward identity detail.
        assert data["face_count"] == 0
        # references metadata, no video list bundled
        assert "videos" not in data
        refs = {ref["id"]: ref for ref in data["references"]}
        assert refs[r1_id]["crop_sha"] == "aa" * 32
        assert refs[r1_id]["image_sha"] == "bb" * 32
        assert refs[r1_id]["status"] == "ready"
    finally:
        _clear()


def test_person_detail_bad_id_404(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        assert client.get("/api/people/99999").status_code == 404
        assert client.get(f"/api/people/{10**40}").status_code == 404
    finally:
        _clear()


def test_person_detail_confirmed_face_count(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            v1, _v2, fr1, _fr2 = _setup(s)
            p = Person(name="Mom"); s.add(p); s.flush()
            s.add(Face(video_id=v1.id, frame_id=fr1.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                       det_score=0.9, crop_sha="11" * 32, person_id=p.id, locked=True))
            s.add(Face(video_id=v1.id, frame_id=fr1.id, det_index=1, bbox=[0.0, 0.0, 1.0, 1.0],
                       det_score=0.9, crop_sha="12" * 32, person_id=p.id, locked=False))
            s.add(Face(video_id=v1.id, frame_id=fr1.id, det_index=2, bbox=[0.0, 0.0, 1.0, 1.0],
                       det_score=0.9, crop_sha="13" * 32, person_id=p.id,
                       locked=True, ignored=True))
            s.commit()
            pid = p.id

        data = client.get(f"/api/people/{pid}").json()["data"]
        assert data["face_count"] == 1
    finally:
        _clear()


def test_list_cover_override_and_fallback(monkeypatch, tmp_path):
    """Mixed set: one person with cover_crop_sha override, one falling back to
    cover_face_id -> Face.crop_sha. Each returns its correct cover."""
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            v1, v2, fr1, fr2 = _setup(s)
            # Person A: explicit cover_crop_sha override (no cover_face_id reliance)
            a = Person(name="A", cover_crop_sha="ov" * 32); s.add(a); s.flush()
            fa = Face(video_id=v1.id, frame_id=fr1.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                      det_score=0.9, crop_sha="fa" * 32, person_id=a.id, locked=True)
            s.add(fa); s.flush()
            a.cover_face_id = fa.id  # present but should be SHADOWED by the override

            # Person B: no override -> falls back to cover_face_id -> Face.crop_sha
            b = Person(name="B"); s.add(b); s.flush()
            fb = Face(video_id=v2.id, frame_id=fr2.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                      det_score=0.9, crop_sha="fb" * 32, person_id=b.id, locked=True)
            s.add(fb); s.flush()
            b.cover_face_id = fb.id
            s.commit()
            a_id, b_id = a.id, b.id

        r = client.get("/api/people")
        assert r.status_code == 200, r.text
        items = {it["id"]: it for it in r.json()["data"]["items"]}
        # A uses its override sha (NOT the cover_face's crop)
        assert items[a_id]["cover_crop_sha"] == "ov" * 32
        # B falls back to the cover face's crop
        assert items[b_id]["cover_crop_sha"] == "fb" * 32
    finally:
        _clear()


def test_list_includes_reference_only_person(monkeypatch, tmp_path):
    """FIX 3c: a person created from a reference with ZERO faces still appears in
    /people — face_count=0, video_count=0, and the reference cover. The list query
    must OUTER-join Face (an inner join would drop the 0-face person)."""
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            v1, v2, fr1, fr2 = _setup(s)
            # Reference-only person: NO faces, but a ready attached reference +
            # cover sourced from the reference crop.
            ro = Person(name="RefOnly", cover_crop_sha="rc" * 32); s.add(ro); s.flush()
            s.add(PersonReference(person_id=ro.id, status="ready",
                                  crop_sha="rc" * 32, image_sha="ri" * 32))
            # A normal faced person, to prove the outer join didn't break them.
            faced = Person(name="Faced"); s.add(faced); s.flush()
            ff = Face(video_id=v1.id, frame_id=fr1.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                      det_score=0.9, crop_sha="ff" * 32, person_id=faced.id, locked=True)
            s.add(ff); s.flush()
            faced.cover_face_id = ff.id
            s.commit()
            ro_id, faced_id = ro.id, faced.id

        r = client.get("/api/people")
        assert r.status_code == 200, r.text
        items = {it["id"]: it for it in r.json()["data"]["items"]}
        # reference-only person present with zero counts + reference cover
        assert ro_id in items
        assert items[ro_id]["face_count"] == 0
        assert items[ro_id]["video_count"] == 0
        assert items[ro_id]["cover_crop_sha"] == "rc" * 32
        # the faced person is unaffected by the outer join
        assert faced_id in items
        assert items[faced_id]["face_count"] == 1
        assert items[faced_id]["video_count"] == 1
        assert items[faced_id]["cover_crop_sha"] == "ff" * 32
    finally:
        _clear()
