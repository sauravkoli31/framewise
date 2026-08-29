"""Task 18 — GET /people/references/{id}/matches.

Ranks unreviewed clusters against a READY reference by medoid-max cosine into
tiers, excludes a given person, caps top_k. Not-ready -> 409; bad id -> 404.
Vectors are constructed at known cosines so tier ordering is deterministic.
"""
import json

import numpy as np

from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.db.models import (Source, Video, DetectionFrame, Face, Person,
                                 FaceCluster, PersonReference)
from framewise.db.session import make_session_factory

from ._helpers import make_client


def _vec(v0: float) -> np.ndarray:
    """Unit 512-vec whose dot with e0=[1,0,...] is ~v0 (cosine == that value)."""
    v = np.zeros(512, dtype=np.float32)
    v[0] = v0
    v[1] = float(np.sqrt(max(0.0, 1.0 - v0 * v0)))
    return l2_normalize(v)


REF = _vec(1.0)  # reference points along e0


def _seed(eng):
    """One ready reference (along e0) + several unreviewed clusters at known
    cosines, one of which belongs to a person we can exclude. Returns ids."""
    out = {}
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a" * 64); s.add(fr); s.flush()

        ref = PersonReference(status="ready", embedding=embedding_vector(REF),
                              crop_sha="re" * 32, det_score=0.9, quality_flags=0,
                              faces_detected=1)
        s.add(ref); s.flush()
        out["ref_id"] = ref.id

        det_counter = {"n": 0}

        def mk_cluster(cos, person_id=None):
            c = FaceCluster(person_id=person_id, size=2, status="unreviewed", version=1)
            s.add(c); s.flush()
            emb = embedding_vector(_vec(cos))
            fids = []
            for _ in range(2):
                di = det_counter["n"]; det_counter["n"] += 1  # unique per natural key
                f = Face(video_id=v.id, frame_id=fr.id, det_index=di, bbox=[0.0, 0.0, 1.0, 1.0],
                         det_score=0.9, crop_sha=f"{di:064d}",
                         embedding=emb, quality_flags=0, aligned=True, cluster_id=c.id)
                s.add(f); s.flush()
                fids.append(f.id)
            c.medoid_face_ids = json.dumps(fids)
            s.flush()
            return c.id

        p = Person(name="Excluded"); s.add(p); s.flush()
        out["person_id"] = p.id
        out["strong"] = mk_cluster(0.60)            # >= REF_STRONG (0.45)
        out["likely"] = mk_cluster(0.40)            # >= REF_LIKELY (0.38)
        out["below_floor"] = mk_cluster(0.20)       # < REF_FLOOR (0.32) -> dropped
        out["excluded"] = mk_cluster(0.55, person_id=p.id)  # strong, but excluded
        s.commit()
    return out


def test_matches_ranked_with_tiers(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        ids = _seed(eng)
        r = client.get(f"/api/people/references/{ids['ref_id']}/matches")
        assert r.status_code == 200, r.text
        items = r.json()["data"]["items"]
        cl_ids = [it["cluster_id"] for it in items]
        # below-floor dropped; excluded NOT excluded here (no person_id filter)
        assert ids["below_floor"] not in cl_ids
        # scores descending
        scores = [it["score"] for it in items]
        assert scores == sorted(scores, reverse=True)
        # tiers correct
        by_id = {it["cluster_id"]: it for it in items}
        assert by_id[ids["strong"]]["tier"] == "strong"
        assert by_id[ids["likely"]]["tier"] == "likely"
    finally:
        _clear()


def test_matches_person_exclusion(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        ids = _seed(eng)
        r = client.get(f"/api/people/references/{ids['ref_id']}/matches",
                       params={"person_id": ids["person_id"]})
        assert r.status_code == 200
        cl_ids = [it["cluster_id"] for it in r.json()["data"]["items"]]
        assert ids["excluded"] not in cl_ids
        assert ids["strong"] in cl_ids
    finally:
        _clear()


def test_matches_top_k_cap(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        ids = _seed(eng)
        # top_k=1 returns only the single best
        r = client.get(f"/api/people/references/{ids['ref_id']}/matches",
                       params={"top_k": 1})
        assert r.status_code == 200
        assert len(r.json()["data"]["items"]) == 1
        # absurd top_k is server-clamped (does not error)
        r2 = client.get(f"/api/people/references/{ids['ref_id']}/matches",
                        params={"top_k": 100000})
        assert r2.status_code == 200
    finally:
        _clear()


def test_matches_not_ready_409(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            ref = PersonReference(status="pending")
            s.add(ref); s.commit()
            rid = ref.id
        r = client.get(f"/api/people/references/{rid}/matches")
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "not_ready"
    finally:
        _clear()


def test_matches_bad_id_404(monkeypatch, tmp_path):
    client, eng = make_client(monkeypatch, tmp_path)
    try:
        assert client.get("/api/people/references/99999/matches").status_code == 404
        assert client.get(f"/api/people/references/{10**40}/matches").status_code == 404
    finally:
        _clear()


def _clear():
    from framewise.api.deps import get_engine
    get_engine.cache_clear()
