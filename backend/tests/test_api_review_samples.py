import json
from fastapi.testclient import TestClient
from sqlalchemy import event
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, FaceCluster
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed_multi_cluster(eng):
    """Three unreviewed clusters with faces spread across videos:
      A - 4 faces over v1/v2/v3 (distinct videos = 3), 2 medoids set (one of which
          overlaps the top-scoring fill face -> pins the <limit dedup edge)
      B - 3 faces over v1/v2 (distinct videos = 2), NO medoids -> pure fallback fill
      C - 1 own face in v1 (distinct videos = 1), a STALE cross-cluster medoid
          pointing at one of A's faces -> pins cross-cluster exclusion
    Returns the expected (ordered) list of (cluster_id, videos, sample_crops).
    """
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        vids = []
        for i in range(3):
            v = Video(source_id=src.id, abs_path=f"/a{i}", content_hash=f"h{i}",
                      filename=f"a{i}"); s.add(v); s.flush(); vids.append(v)
        frs = []
        for v in vids:
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha=str(v.id) * 64)
            s.add(fr); s.flush(); frs.append(fr)

        cA = FaceCluster(size=10, status="unreviewed", version=1); s.add(cA); s.flush()
        cB = FaceCluster(size=5, status="unreviewed", version=1); s.add(cB); s.flush()
        cC = FaceCluster(size=1, status="unreviewed", version=1); s.add(cC); s.flush()

        # det_index must be unique per (video, frame); track a per-video counter.
        di = {v.id: 0 for v in vids}

        def mkface(cluster, vi, score, sha):
            v, fr = vids[vi], frs[vi]
            f = Face(video_id=v.id, frame_id=fr.id, det_index=di[v.id], bbox=[0.0, 0.0, 1.0, 1.0],
                     det_score=score, crop_sha=sha, quality_flags=0, aligned=True,
                     cluster_id=cluster.id)
            di[v.id] += 1
            s.add(f); s.flush(); return f

        fA1 = mkface(cA, 0, 0.95, "cropA1")
        mkface(cA, 1, 0.90, "cropA2")
        fA3 = mkface(cA, 2, 0.85, "cropA3")
        mkface(cA, 0, 0.80, "cropA4")
        cA.medoid_face_ids = json.dumps([fA3.id, fA1.id])

        mkface(cB, 0, 0.70, "cropB1")
        mkface(cB, 1, 0.60, "cropB2")
        mkface(cB, 0, 0.50, "cropB3")

        mkface(cC, 0, 0.40, "cropC1")
        cC.medoid_face_ids = json.dumps([fA1.id])  # stale cross-cluster medoid

        s.commit()
        return [
            (cA.id, 3, ["cropA3", "cropA1", "cropA2"]),
            (cB.id, 2, ["cropB1", "cropB2", "cropB3"]),
            (cC.id, 1, ["cropC1"]),
        ]


def test_review_list_exact_counts_and_crops(monkeypatch, tmp_path):
    """Characterization test pinning the byte-for-byte review_list output on a
    multi-cluster fixture: item order, per-cluster video_count and sample_crops
    (ids/shas/order), incl. the medoid-overlap-under-limit and cross-cluster
    exclusion edges. Guards the N+1 batching refactor."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        expected = _seed_multi_cluster(eng)
        body = client.get("/api/clusters/review").json()["data"]
        assert body["total"] == 3
        items = body["items"]
        assert [i["cluster_id"] for i in items] == [e[0] for e in expected]
        for item, (cid, videos, crops) in zip(items, expected):
            assert item["cluster_id"] == cid
            assert item["videos"] == videos
            assert item["sample_crops"] == crops
            assert item["suggestions"] == []
            assert item["hero_sha"] is None
    finally:
        get_engine.cache_clear()


def test_review_list_query_count_is_bounded(monkeypatch, tmp_path):
    """The endpoint must not fan out per-cluster: the video-count and sample-crop
    lookups are batched, so total DB queries stay small and constant regardless
    of how many clusters are on the page (locks in the #22 N+1 fix)."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        _seed_multi_cluster(eng)
        n = {"q": 0}

        def _before(*a, **k):
            n["q"] += 1

        event.listen(eng, "before_cursor_execute", _before)
        try:
            resp = client.get("/api/clusters/review")
        finally:
            event.remove(eng, "before_cursor_execute", _before)
        assert resp.status_code == 200
        # 3 clusters, each with medoids/faces: the old per-cluster path issued a
        # distinct COUNT + medoid get(s) + a fill SELECT per cluster (>12). Batched,
        # the whole page resolves in a handful of queries.
        assert n["q"] <= 10, f"expected batched query count, got {n['q']}"
    finally:
        get_engine.cache_clear()


def test_review_summary_skips_expensive_suggestion_generation(monkeypatch, tmp_path):
    """Global badges may refresh after every video without rebuilding face reps."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        _seed_multi_cluster(eng)

        def suggestions_must_not_run(*_args, **_kwargs):
            raise AssertionError("summary refresh generated suggestions")

        monkeypatch.setattr(
            "framewise.faces.suggest.cluster_suggestions",
            suggestions_must_not_run,
        )
        response = client.get(
            "/api/clusters/review", params={"include_suggestions": "false"}
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["total"] == 3
        assert data["items"]
        assert all(item["suggestions"] == [] for item in data["items"])
    finally:
        get_engine.cache_clear()


def test_review_list_includes_sample_crops(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            c = FaceCluster(size=3, status="unreviewed", version=1); s.add(c); s.flush()
            fids = []
            for i in range(3):
                f = Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9 - i*0.1,
                         crop_sha=f"{i:064d}", quality_flags=0, aligned=True, cluster_id=c.id)
                s.add(f); s.flush(); fids.append(f.id)
            c.medoid_face_ids = json.dumps([fids[1]])
            s.commit()
        item = client.get("/api/clusters/review").json()["data"]["items"][0]
        assert "sample_crops" in item and len(item["sample_crops"]) >= 1
        assert item["sample_crops"][0] == f"{1:064d}"
    finally:
        get_engine.cache_clear()


def test_sample_crops_dedup_when_medoid_is_top_scoring(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            c = FaceCluster(size=3, status="unreviewed", version=1); s.add(c); s.flush()
            top = None
            for i in range(3):
                f = Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9 - i*0.1,
                         crop_sha=f"{i:064d}", quality_flags=0, aligned=True, cluster_id=c.id)
                s.add(f); s.flush()
                if i == 0:
                    top = f.id  # also the highest det_score -> appears in BOTH medoid + fill
            c.medoid_face_ids = json.dumps([top])
            s.commit()
        crops = client.get("/api/clusters/review").json()["data"]["items"][0]["sample_crops"]
        assert len(crops) == len(set(crops))   # no duplicate even though medoid == top-scoring
    finally:
        get_engine.cache_clear()


def test_sample_crops_excludes_cross_cluster_medoid(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            other = FaceCluster(size=1, status="unreviewed", version=1); s.add(other); s.flush()
            of = Face(video_id=v.id, frame_id=fr.id, det_index=9, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.99,
                      crop_sha="f"*64, quality_flags=0, aligned=True, cluster_id=other.id)
            s.add(of); s.flush()
            c = FaceCluster(size=1, status="unreviewed", version=1); s.add(c); s.flush()
            own = Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.5,
                       crop_sha="0"*64, quality_flags=0, aligned=True, cluster_id=c.id)
            s.add(own); s.flush()
            c.medoid_face_ids = json.dumps([of.id])   # stale medoid pointing at OTHER cluster's face
            s.commit(); cid = c.id
        items = {i["cluster_id"]: i for i in client.get("/api/clusters/review").json()["data"]["items"]}
        assert "f"*64 not in items[cid]["sample_crops"]      # cross-cluster face excluded
        assert "0"*64 in items[cid]["sample_crops"]          # own face still shown
    finally:
        get_engine.cache_clear()
