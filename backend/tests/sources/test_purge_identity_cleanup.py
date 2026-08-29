import os
"""Identity cleanup in the chunked purge (ghost-cluster regression).

BUG: ``purge_source_derived`` deleted a source's faces/videos but never the
FaceCluster/Person rows they pointed at. A cluster whose ONLY faces belonged to
the purged source survived as a ghost — 'unreviewed', zero faces — and surfaced
in GET /clusters/review forever with videos:0.

The purge now ends with a set-based identity pass (mirroring the orphan pass in
the retired ``service.purge_source``): clusters with no surviving faces are
deleted; people with no faces, no clusters AND no PersonReference are deleted
(unlike the retired purge, a person that still has a reference photo is KEPT —
references are library-wide data the purge never touches); a surviving person's
dangling cover_face_id is nulled. All guards are LIBRARY-WIDE existence checks,
never source-scoped, so nothing shared with another source is removed.
"""
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import (
    Base, DetectionFrame, Face, FaceCluster, Person, PersonReference, Source,
    Video,
)
from framewise.db.session import make_engine, make_session_factory
from framewise.sources.purge import purge_source_derived


def _session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def _usha(label: str, tag: str) -> str:
    seed = f"{label}{tag}".encode().hex()
    return (seed + "0" * 64)[:64]


def _seed_face(s, *, source_id, label, cluster, person=None):
    """One video + frame + face on ``source_id``, wired to ``cluster``/``person``.
    Returns the face."""
    v = Video(source_id=source_id, abs_path=f"/{label}/v", content_hash=label,
              filename=f"{label}.mp4")
    s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha=_usha(label, "fr"))
    s.add(fr); s.flush()
    f = Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
             crop_sha=_usha(label, "crop"), quality_flags=0, aligned=True,
             cluster_id=cluster.id, person_id=person.id if person else None)
    s.add(f); s.flush()
    return f


def _count(s, model) -> int:
    return s.scalar(select(func.count()).select_from(model))


def test_purge_deletes_ghost_cluster_and_orphan_person(tmp_path):
    """A cluster/person whose only faces belonged to the purged source must be
    deleted with it — no 'unreviewed' ghost left for the review queue."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        src = Source(label="A", root_path="/a"); s.add(src); s.flush()
        p = Person(name="Ghost"); s.add(p); s.flush()
        c = FaceCluster(person_id=p.id, size=1, status="unreviewed", version=1)
        s.add(c); s.flush()
        _seed_face(s, source_id=src.id, label="a", cluster=c, person=p)
        s.commit()
        sid = src.id

        result = purge_source_derived(s, sid, chunk_size=1)
        assert result.done
        assert result.face_clusters == 1 and result.people == 1
        assert _count(s, FaceCluster) == 0, "ghost cluster must be purged"
        assert _count(s, Person) == 0, "orphan person must be purged"
        assert s.get(Source, sid) is not None


def test_purge_keeps_cluster_and_person_with_faces_elsewhere(tmp_path):
    """A cluster/person that still has a face in ANOTHER source survives — the
    guards are library-wide existence checks, never source-scoped."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        a = Source(label="A", root_path="/a"); s.add(a)
        b = Source(label="B", root_path="/b"); s.add(b); s.flush()
        p = Person(name="Shared"); s.add(p); s.flush()
        c = FaceCluster(person_id=p.id, size=2, status="unreviewed", version=1)
        s.add(c); s.flush()
        _seed_face(s, source_id=a.id, label="a", cluster=c, person=p)
        keeper = _seed_face(s, source_id=b.id, label="b", cluster=c, person=p)
        s.commit()

        result = purge_source_derived(s, a.id, chunk_size=1)
        assert result.done
        assert result.face_clusters == 0 and result.people == 0
        assert s.get(FaceCluster, c.id) is not None, \
            "a cluster with surviving faces in another source must be kept"
        assert s.get(Person, p.id) is not None
        assert s.get(Face, keeper.id) is not None


def test_purge_keeps_person_with_reference_photo(tmp_path):
    """A person left with zero faces but a PersonReference attached is KEPT (its
    emptied cluster still goes). References are library-wide data the purge never
    deletes, so the person that anchors them must survive too."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        src = Source(label="A", root_path="/a"); s.add(src); s.flush()
        p = Person(name="With ref"); s.add(p); s.flush()
        s.add(PersonReference(person_id=p.id, status="ready",
                              image_sha=_usha("ref", "img"),
                              crop_sha=_usha("ref", "crop")))
        c = FaceCluster(person_id=p.id, size=1, status="unreviewed", version=1)
        s.add(c); s.flush()
        _seed_face(s, source_id=src.id, label="a", cluster=c, person=p)
        s.commit()

        result = purge_source_derived(s, src.id, chunk_size=1)
        assert result.done
        assert result.face_clusters == 1, "the emptied cluster is still a ghost"
        assert result.people == 0
        assert s.get(Person, p.id) is not None, \
            "a person with a reference photo must survive the purge"
        assert _count(s, PersonReference) == 1


def test_purge_nulls_dangling_cover_on_surviving_person(tmp_path):
    """A surviving person whose cover_face_id pointed at a purged face gets the
    cover nulled (no FK on the column), as the retired purge did."""
    eng, Session = _session(tmp_path)
    with Session() as s:
        a = Source(label="A", root_path="/a"); s.add(a)
        b = Source(label="B", root_path="/b"); s.add(b); s.flush()
        p = Person(name="Survivor"); s.add(p); s.flush()
        c = FaceCluster(person_id=p.id, size=2, status="confirmed", version=1)
        s.add(c); s.flush()
        purged_cover = _seed_face(s, source_id=a.id, label="a", cluster=c, person=p)
        _seed_face(s, source_id=b.id, label="b", cluster=c, person=p)
        p.cover_face_id = purged_cover.id
        s.commit()
        pid = p.id

        purge_source_derived(s, a.id, chunk_size=1)
        got = s.get(Person, pid)
        assert got is not None
        assert got.cover_face_id is None, \
            "a cover pointing at a purged face must be nulled"


def test_review_list_excludes_purged_ghost_cluster(monkeypatch, tmp_path):
    """End-to-end: an 'unreviewed' cluster visible in GET /clusters/review before
    the purge disappears from the review queue after its source is purged."""
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", os.environ["FRAMEWISE_DATABASE_URL"])
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    try:
        eng = get_engine()
        Base.metadata.create_all(eng)
        client = TestClient(create_app(serve_spa=False),
                            base_url="http://localhost",
                            raise_server_exceptions=False)
        with make_session_factory(eng)() as s:
            src = Source(label="A", root_path="/a"); s.add(src); s.flush()
            c = FaceCluster(size=1, status="unreviewed", version=1)
            s.add(c); s.flush()
            _seed_face(s, source_id=src.id, label="a", cluster=c)
            s.commit()
            sid, cid = src.id, c.id

        before = client.get("/api/clusters/review").json()["data"]["items"]
        assert any(it["cluster_id"] == cid for it in before), \
            "seeded cluster must be in the review queue before the purge"

        with make_session_factory(eng)() as s:
            purge_source_derived(s, sid)

        after = client.get("/api/clusters/review").json()["data"]
        assert all(it["cluster_id"] != cid for it in after["items"]), \
            "purged source's ghost cluster must leave the review queue"
        assert after["total"] == 0
    finally:
        get_engine.cache_clear()
