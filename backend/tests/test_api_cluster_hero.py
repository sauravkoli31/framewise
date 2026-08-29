"""TDD tests for:
  - GET /api/clusters/review  → items carry hero_sha + videos count
  - GET /api/clusters/{cid}/hero  → lazy hero computation / cache / edge cases
"""
import json

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, DetectionFrame, Face, FaceCluster, Source, Video
from framewise.db.session import make_session_factory

# ---------------------------------------------------------------------------
# Re-use the frame/face/artifact helpers from test_faces_hero (module-level)
# ---------------------------------------------------------------------------
from test_faces_hero import (
    _add_cluster,
    _add_detection_frame,
    _add_face,
    _add_source_video,
    _save_frame,
    _sharp_img,
)

# ---------------------------------------------------------------------------
# App fixture helpers
# ---------------------------------------------------------------------------

RNG = np.random.default_rng(99)


def _client(monkeypatch, tmp_path):
    """Build a TestClient backed by a fresh in-process legacy database DB."""
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine()
    Base.metadata.create_all(eng)
    client = TestClient(
        create_app(serve_spa=False),
        base_url="http://localhost",
        raise_server_exceptions=False,
    )
    return client, eng


# ---------------------------------------------------------------------------
# Test 1 — review queue carries hero_sha + videos count
# ---------------------------------------------------------------------------


def test_review_queue_carries_hero_and_videos(monkeypatch, tmp_path):
    """GET /api/clusters/review items include hero_sha and per-cluster video count."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        data_dir = tmp_path / "data"

        import framewise.faces.hero as hero_mod
        monkeypatch.setattr(hero_mod, "DATA_DIR", data_dir)

        hero_sha = "h" * 64

        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x")
            s.add(src)
            s.flush()

            # Two distinct videos
            v1 = Video(
                source_id=src.id,
                abs_path="/a/v1.mp4",
                content_hash="a" * 64,
                filename="v1.mp4",
                status="ready",
            )
            v2 = Video(
                source_id=src.id,
                abs_path="/a/v2.mp4",
                content_hash="b" * 64,
                filename="v2.mp4",
                status="ready",
            )
            s.add_all([v1, v2])
            s.flush()

            fr1 = DetectionFrame(video_id=v1.id, ts_seconds=0.0, image_sha="f" * 64)
            fr2 = DetectionFrame(video_id=v2.id, ts_seconds=0.0, image_sha="g" * 64)
            s.add_all([fr1, fr2])
            s.flush()

            # Cluster with hero_sha pre-set, faces spanning both videos
            c = FaceCluster(status="unreviewed", hero_sha=hero_sha, size=2)
            s.add(c)
            s.flush()

            s.add(
                Face(
                    video_id=v1.id,
                    frame_id=fr1.id,
                    det_index=0,
                    bbox=[0.0, 0.0, 1.0, 1.0],
                    det_score=0.9,
                    crop_sha="c" * 64,
                    quality_flags=0,
                    cluster_id=c.id,
                )
            )
            s.add(
                Face(
                    video_id=v2.id,
                    frame_id=fr2.id,
                    det_index=0,
                    bbox=[0.0, 0.0, 1.0, 1.0],
                    det_score=0.85,
                    crop_sha="d" * 64,
                    quality_flags=0,
                    cluster_id=c.id,
                )
            )
            s.commit()
            cid = c.id

        resp = client.get("/api/clusters/review")
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["ok"] is True
        items = payload["data"]["items"]
        target = next((i for i in items if i["cluster_id"] == cid), None)
        assert target is not None, f"Cluster {cid} not in review queue"
        assert target["hero_sha"] == hero_sha, (
            f"Expected hero_sha={hero_sha!r}, got {target['hero_sha']!r}"
        )
        assert target["videos"] == 2, (
            f"Expected videos=2 (two distinct video_ids), got {target['videos']}"
        )
    finally:
        get_engine.cache_clear()


# ---------------------------------------------------------------------------
# Test 2 — hero endpoint returns cached value without calling pick_hero
# ---------------------------------------------------------------------------


def test_hero_endpoint_returns_cached(monkeypatch, tmp_path):
    """When hero_sha + hero_face_id already set and face still in cluster → 200
    with cached values; pick_hero must NOT be called."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        import framewise.faces.hero as hero_mod

        def _raise_if_called(s, cluster):
            raise AssertionError("pick_hero must not be called when hero is cached")

        monkeypatch.setattr(hero_mod, "pick_hero", _raise_if_called)

        hero_sha = "e" * 64

        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x")
            s.add(src)
            s.flush()
            v = Video(
                source_id=src.id,
                abs_path="/a",
                content_hash="c" * 64,
                filename="a.mp4",
                status="ready",
            )
            s.add(v)
            s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=0.0, image_sha="f" * 64)
            s.add(fr)
            s.flush()

            c = FaceCluster(status="unreviewed", size=1)
            s.add(c)
            s.flush()

            face = Face(
                video_id=v.id,
                frame_id=fr.id,
                det_index=0,
                bbox=[0.0, 0.0, 1.0, 1.0],
                det_score=0.9,
                crop_sha="a" * 64,
                quality_flags=0,
                cluster_id=c.id,
            )
            s.add(face)
            s.flush()

            c.hero_sha = hero_sha
            c.hero_face_id = face.id
            s.commit()
            cid, fid = c.id, face.id

        resp = client.get(f"/api/clusters/{cid}/hero")
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["data"]["hero_sha"] == hero_sha
        assert data["data"]["face_id"] == fid
    finally:
        get_engine.cache_clear()


# ---------------------------------------------------------------------------
# Test 3 — hero endpoint recomputes when hero face was ejected from cluster
# ---------------------------------------------------------------------------


def test_hero_endpoint_recomputes_when_hero_ejected(monkeypatch, tmp_path):
    """When hero_face_id points at a face no longer in the cluster, recompute
    from remaining faces and persist new values."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        data_dir = tmp_path / "data"
        import framewise.faces.hero as hero_mod
        monkeypatch.setattr(hero_mod, "DATA_DIR", data_dir)

        img = _sharp_img(300, 300)
        sha_img = _save_frame(data_dir, img)

        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x")
            s.add(src)
            s.flush()
            v = Video(
                source_id=src.id,
                abs_path="/a",
                content_hash="c" * 64,
                filename="a.mp4",
                status="ready",
            )
            s.add(v)
            s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=0.0, image_sha=sha_img)
            s.add(fr)
            s.flush()

            c = FaceCluster(status="unreviewed", size=1)
            s.add(c)
            s.flush()

            # The "ejected" face — cluster_id reassigned to None
            ejected = Face(
                video_id=v.id,
                frame_id=fr.id,
                det_index=0,
                bbox=[10.0, 10.0, 110.0, 110.0],
                det_score=0.9,
                crop_sha="z" * 64,
                quality_flags=0,
                cluster_id=None,  # no longer in this cluster
            )
            s.add(ejected)
            s.flush()

            # The remaining good face still in the cluster
            good = Face(
                video_id=v.id,
                frame_id=fr.id,
                det_index=1,
                bbox=[10.0, 10.0, 110.0, 110.0],
                det_score=0.85,
                crop_sha="y" * 64,
                quality_flags=0,
                cluster_id=c.id,
            )
            s.add(good)
            s.flush()

            c.hero_sha = "stale_sha"
            c.hero_face_id = ejected.id  # points at ejected face
            s.commit()
            cid = c.id
            good_fid = good.id

        resp = client.get(f"/api/clusters/{cid}/hero")
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["data"]["face_id"] == good_fid, (
            f"Expected recomputed hero face_id={good_fid}, got {data['data']['face_id']}"
        )
        assert data["data"]["hero_sha"] is not None
        assert data["data"]["hero_sha"] != "stale_sha"

        # Verify persistence
        with make_session_factory(eng)() as s:
            c_after = s.get(FaceCluster, cid)
            assert c_after.hero_face_id == good_fid
            assert c_after.hero_sha == data["data"]["hero_sha"]
    finally:
        get_engine.cache_clear()


# ---------------------------------------------------------------------------
# Test 4 — hero endpoint computes when hero_sha is None
# ---------------------------------------------------------------------------


def test_hero_endpoint_computes_when_missing(monkeypatch, tmp_path):
    """Cluster has faces + frames but hero_sha is None → 200 with computed sha;
    FaceCluster row updated."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        data_dir = tmp_path / "data"
        import framewise.faces.hero as hero_mod
        monkeypatch.setattr(hero_mod, "DATA_DIR", data_dir)

        img = _sharp_img(300, 300)
        sha_img = _save_frame(data_dir, img)

        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x")
            s.add(src)
            s.flush()
            v = Video(
                source_id=src.id,
                abs_path="/a",
                content_hash="d" * 64,
                filename="a.mp4",
                status="ready",
            )
            s.add(v)
            s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=0.0, image_sha=sha_img)
            s.add(fr)
            s.flush()

            c = FaceCluster(status="unreviewed", size=1)
            s.add(c)
            s.flush()

            face = Face(
                video_id=v.id,
                frame_id=fr.id,
                det_index=0,
                bbox=[10.0, 10.0, 110.0, 110.0],
                det_score=0.9,
                crop_sha="w" * 64,
                quality_flags=0,
                cluster_id=c.id,
            )
            s.add(face)
            s.commit()
            cid = c.id
            fid = face.id

        resp = client.get(f"/api/clusters/{cid}/hero")
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["data"]["face_id"] == fid
        assert data["data"]["hero_sha"] is not None

        # Verify DB persistence
        with make_session_factory(eng)() as s:
            c_after = s.get(FaceCluster, cid)
            assert c_after.hero_sha == data["data"]["hero_sha"]
            assert c_after.hero_face_id == fid
    finally:
        get_engine.cache_clear()


# ---------------------------------------------------------------------------
# Test 5 — 404 for unknown cluster and huge int
# ---------------------------------------------------------------------------


def test_hero_endpoint_404_unknown_cluster(monkeypatch, tmp_path):
    """GET /api/clusters/999999/hero → 404; a huge int (10**20) also → 404 not 500."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        resp = client.get("/api/clusters/999999/hero")
        assert resp.status_code == 404
        data = resp.json()
        assert data["ok"] is False
        assert data["error"]["code"] == "not_found"

        # Huge int that overflows legacy database INTEGER
        huge = 10 ** 20
        resp2 = client.get(f"/api/clusters/{huge}/hero")
        assert resp2.status_code == 404, (
            f"Expected 404 for huge int cluster id, got {resp2.status_code}"
        )
    finally:
        get_engine.cache_clear()


# ---------------------------------------------------------------------------
# Test 6 — cluster with no faces → 200 with null face_id / hero_sha
# ---------------------------------------------------------------------------


def test_hero_endpoint_null_for_empty_cluster(monkeypatch, tmp_path):
    """Cluster exists but has no faces → 200 {face_id: null, hero_sha: null}."""
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            c = FaceCluster(status="unreviewed", size=0)
            s.add(c)
            s.commit()
            cid = c.id

        resp = client.get(f"/api/clusters/{cid}/hero")
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["data"]["face_id"] is None
        assert data["data"]["hero_sha"] is None
    finally:
        get_engine.cache_clear()
