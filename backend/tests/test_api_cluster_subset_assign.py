import numpy as np
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import (
    Base, Source, Video, DetectionFrame, Face, Person, FaceCluster,
)
from framewise.db.session import make_session_factory
from framewise.contracts.embeddings import embedding_vector, l2_normalize


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed_cluster(eng, n=4, status="unreviewed"):
    """Seed one unreviewed cluster of `n` unassigned faces. Returns
    (cluster_id, version, [face_ids])."""
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        c = FaceCluster(size=n, status=status, version=1); s.add(c); s.flush()
        e = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
        face_ids = []
        for i in range(n):
            f = Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                     crop_sha=f"{i:064d}", embedding=embedding_vector(e), quality_flags=0,
                     aligned=True, cluster_id=c.id)
            s.add(f); s.flush(); face_ids.append(f.id)
        s.commit()
        return c.id, c.version, face_ids


def _face_rows(eng, ids):
    with make_session_factory(eng)() as s:
        return {fid: s.get(Face, fid) and {
            "person_id": s.get(Face, fid).person_id,
            "cluster_id": s.get(Face, fid).cluster_id,
            "locked": s.get(Face, fid).locked,
            "ignored": s.get(Face, fid).ignored,
        } for fid in ids}


def _hdr():
    return {"origin": "http://localhost"}


# ---- §5.4 review-queue total -------------------------------------------------

def test_review_returns_total(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        for _ in range(3):
            _seed_cluster(eng, n=2)
        data = client.get("/api/clusters/review").json()["data"]
        assert "total" in data
        assert data["total"] == 3
        assert len(data["items"]) == 3
    finally:
        get_engine.cache_clear()


def test_review_total_counts_only_unreviewed(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        _seed_cluster(eng, n=2, status="unreviewed")
        _seed_cluster(eng, n=2, status="named")
        _seed_cluster(eng, n=2, status="ignored")
        data = client.get("/api/clusters/review").json()["data"]
        assert data["total"] == 1
    finally:
        get_engine.cache_clear()


# ---- §5.5 subset assign ------------------------------------------------------

def test_name_with_face_ids_assigns_subset_and_ejects_rest(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        cid, ver, fids = _seed_cluster(eng, n=4)
        keep = fids[:2]
        rest = fids[2:]
        r = client.post(f"/api/clusters/{cid}/name",
                        json={"version": ver, "name": "Mom", "face_ids": keep},
                        headers=_hdr())
        assert r.status_code == 200, r.text
        pid = r.json()["data"]["person_id"]

        rows = _face_rows(eng, fids)
        # kept faces: assigned to the new person, locked, still in the cluster
        for fid in keep:
            assert rows[fid]["person_id"] == pid
            assert rows[fid]["locked"] is True
            assert rows[fid]["cluster_id"] == cid
        # ejected faces: back to unsorted (no person, no cluster, unlocked, not ignored)
        for fid in rest:
            assert rows[fid]["person_id"] is None
            assert rows[fid]["cluster_id"] is None
            assert rows[fid]["locked"] is False
            assert rows[fid]["ignored"] is False
    finally:
        get_engine.cache_clear()


def test_name_with_face_ids_single_version_bump(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        cid, ver, fids = _seed_cluster(eng, n=4)
        r = client.post(f"/api/clusters/{cid}/name",
                        json={"version": ver, "name": "Mom", "face_ids": fids[:1]},
                        headers=_hdr())
        assert r.status_code == 200
        assert r.json()["data"]["cluster_version"] == ver + 1
        with make_session_factory(eng)() as s:
            assert s.get(FaceCluster, cid).version == ver + 1
    finally:
        get_engine.cache_clear()


def test_name_with_face_ids_undo_restores_everything(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        cid, ver, fids = _seed_cluster(eng, n=4)
        before = _face_rows(eng, fids)
        r = client.post(f"/api/clusters/{cid}/name",
                        json={"version": ver, "name": "Mom", "face_ids": fids[:2]},
                        headers=_hdr())
        assert r.status_code == 200
        tok = r.json()["data"]["undo_token"]

        u = client.post("/api/actions/undo", json={"undo_token": tok}, headers=_hdr())
        assert u.status_code == 200

        after = _face_rows(eng, fids)
        assert after == before          # full prior state restored (assign + eject)
        with make_session_factory(eng)() as s:
            c = s.get(FaceCluster, cid)
            assert c.version == ver and c.status == "unreviewed"
            # the auto-created person was dropped on undo
            assert s.scalar(__import__("sqlalchemy").select(
                __import__("sqlalchemy").func.count()).select_from(Person)) == 0
    finally:
        get_engine.cache_clear()


def test_name_with_stray_face_ids_clamped(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        cid, ver, fids = _seed_cluster(eng, n=3)
        # mix in ids that don't belong to this cluster; they are ignored
        r = client.post(f"/api/clusters/{cid}/name",
                        json={"version": ver, "name": "Mom",
                              "face_ids": [fids[0], 999999]},
                        headers=_hdr())
        assert r.status_code == 200
        rows = _face_rows(eng, fids)
        assert rows[fids[0]]["cluster_id"] == cid          # the valid one assigned
        assert rows[fids[1]]["cluster_id"] is None          # the rest ejected
        assert rows[fids[2]]["cluster_id"] is None
    finally:
        get_engine.cache_clear()


def test_name_face_ids_respects_version_check(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        cid, ver, fids = _seed_cluster(eng, n=3)
        r = client.post(f"/api/clusters/{cid}/name",
                        json={"version": ver + 5, "name": "Mom", "face_ids": fids[:1]},
                        headers=_hdr())
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "cluster_superseded"
    finally:
        get_engine.cache_clear()


def test_name_without_face_ids_assigns_whole_cluster(monkeypatch, tmp_path):
    """Regression: omitting face_ids assigns the entire cluster (today's behavior)."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        cid, ver, fids = _seed_cluster(eng, n=4)
        r = client.post(f"/api/clusters/{cid}/name",
                        json={"version": ver, "name": "Mom"}, headers=_hdr())
        assert r.status_code == 200
        pid = r.json()["data"]["person_id"]
        rows = _face_rows(eng, fids)
        for fid in fids:
            assert rows[fid]["person_id"] == pid
            assert rows[fid]["locked"] is True
            assert rows[fid]["cluster_id"] == cid
    finally:
        get_engine.cache_clear()
