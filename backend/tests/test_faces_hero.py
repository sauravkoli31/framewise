"""Tests for framewise.faces.hero — hero selection, portrait crop, sharpness gate.

TDD: these tests are written BEFORE hero.py exists.
"""
import json

import cv2
import numpy as np
import pytest
from sqlalchemy import select

import framewise.faces.hero as hero
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import Base, DetectionFrame, Face, FaceCluster, Source, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.media.artifacts import save_image_bytes

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

RNG = np.random.default_rng(42)


def _sharp_img(h: int = 200, w: int = 200) -> np.ndarray:
    """Return a sharp (high Laplacian variance) BGR image."""
    return RNG.integers(0, 255, (h, w, 3), dtype=np.uint8)


def _blurry_img(h: int = 200, w: int = 200) -> np.ndarray:
    """Return a blurry image that will have Laplacian variance well below 60."""
    img = _sharp_img(h, w)
    return cv2.GaussianBlur(img, (31, 31), 12)


def _save_frame(data_dir, img: np.ndarray) -> str:
    """Encode img as JPEG and store it as a DETECTION artifact; return sha."""
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return save_image_bytes(data_dir, ArtifactKind.DETECTION, buf.tobytes())


def _make_db(tmp_path):
    """Create an in-memory (file-backed) SQLite DB and return (engine, Session)."""
    eng = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def _add_source_video(s) -> tuple[int, int]:
    """Insert a minimal Source + Video row; return (source_id, video_id)."""
    src = Source(label="test", root_path="/tmp/test")
    s.add(src)
    s.flush()
    vid = Video(
        source_id=src.id,
        abs_path="/tmp/test/v.mp4",
        content_hash="a" * 64,
        filename="v.mp4",
    )
    s.add(vid)
    s.flush()
    return src.id, vid.id


def _add_detection_frame(s, video_id: int, image_sha: str) -> int:
    """Insert a DetectionFrame and return its id."""
    df = DetectionFrame(video_id=video_id, ts_seconds=0.0, image_sha=image_sha)
    s.add(df)
    s.flush()
    return df.id


def _add_face(s, video_id: int, frame_id: int, cluster_id: int, *,
              det_score: float = 0.9,
              bbox: list = None,
              quality_flags: int = 0) -> int:
    """Insert a Face row and return its id.

    det_index is auto-incremented per (video_id, frame_id) pair to avoid
    the unique constraint on (video_id, frame_id, det_index).
    """
    from sqlalchemy import func as sqlfunc
    if bbox is None:
        bbox = [10.0, 10.0, 110.0, 110.0]  # 100×100 bbox
    existing_max = s.scalar(
        select(sqlfunc.max(Face.det_index)).where(
            Face.video_id == video_id, Face.frame_id == frame_id
        )
    )
    idx = 0 if existing_max is None else existing_max + 1
    f = Face(
        video_id=video_id,
        frame_id=frame_id,
        det_index=idx,
        bbox=json.dumps(bbox),
        det_score=det_score,
        crop_sha="b" * 64,
        quality_flags=quality_flags,
        cluster_id=cluster_id,
    )
    s.add(f)
    s.flush()
    return f.id


def _add_cluster(s, status: str = "unreviewed") -> int:
    c = FaceCluster(status=status)
    s.add(c)
    s.flush()
    return c.id


# ---------------------------------------------------------------------------
# Test 1: ranking prefers score × area
# ---------------------------------------------------------------------------

def test_ranking_prefers_score_times_area(tmp_path, monkeypatch):
    monkeypatch.setattr(hero, "DATA_DIR", tmp_path)
    eng, Session = _make_db(tmp_path)

    sharp_a = _sharp_img(400, 400)
    sharp_b = _sharp_img(400, 400)
    sha_a = _save_frame(tmp_path, sharp_a)
    sha_b = _save_frame(tmp_path, sharp_b)

    with Session() as s:
        _, vid = _add_source_video(s)
        cid = _add_cluster(s)
        fra = _add_detection_frame(s, vid, sha_a)
        frb = _add_detection_frame(s, vid, sha_b)
        # Face A: higher score × area  (score=0.95, big bbox 150×150 => 22500)
        fid_a = _add_face(s, vid, fra, cid, det_score=0.95, bbox=[10.0, 10.0, 160.0, 160.0])
        # Face B: lower score × area  (score=0.70, bbox 100×100 => 10000)
        fid_b = _add_face(s, vid, frb, cid, det_score=0.70, bbox=[10.0, 10.0, 110.0, 110.0])
        clust = s.get(FaceCluster, cid)
        result = hero.pick_hero(s, clust)
        assert result is not None
        face_id, sha = result
        assert face_id == fid_a, "Expected the higher score×area face to win"
        assert sha is not None
        # Verify saved artifact is a valid JPEG with ~3:4 aspect and longest side ≤ 768
        art_path = artifact_path(tmp_path, ArtifactKind.HERO, sha)
        assert art_path.exists()
        decoded = cv2.imread(str(art_path))
        assert decoded is not None
        h, w = decoded.shape[:2]
        assert max(h, w) <= 768
        aspect = w / h
        assert 0.70 <= aspect <= 0.80, f"Expected ~3:4 portrait, got w={w} h={h} ratio={aspect:.3f}"
        s.commit()


# ---------------------------------------------------------------------------
# Test 2: sharpness gate falls back to runner-up
# ---------------------------------------------------------------------------

def test_sharpness_falls_back_to_next_candidate(tmp_path, monkeypatch):
    """Blurry top candidate is demoted; sharp runner-up wins.

    We use a large image (600×600) to ensure the blurry crop's Laplacian
    variance is definitively < 60 after heavy GaussianBlur(31,31,12).
    """
    monkeypatch.setattr(hero, "DATA_DIR", tmp_path)
    eng, Session = _make_db(tmp_path)

    # Verify the blurry fixture is actually below threshold before testing
    blurry_raw = _blurry_img(600, 600)
    ok, buf = cv2.imencode(".jpg", blurry_raw)
    blurry_reloaded = cv2.imdecode(np.frombuffer(buf.tobytes(), np.uint8), cv2.IMREAD_COLOR)
    gray = cv2.cvtColor(blurry_reloaded, cv2.COLOR_BGR2GRAY)
    blurry_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    assert blurry_var < hero.SHARP_MIN, (
        f"Fixture setup error: blurry frame variance={blurry_var:.2f} not < {hero.SHARP_MIN}"
    )

    sharp_raw = _sharp_img(600, 600)
    ok2, buf2 = cv2.imencode(".jpg", sharp_raw)
    sharp_reloaded = cv2.imdecode(np.frombuffer(buf2.tobytes(), np.uint8), cv2.IMREAD_COLOR)
    gray2 = cv2.cvtColor(sharp_reloaded, cv2.COLOR_BGR2GRAY)
    sharp_var = float(cv2.Laplacian(gray2, cv2.CV_64F).var())
    assert sharp_var > hero.SHARP_MIN, (
        f"Fixture setup error: sharp frame variance={sharp_var:.2f} not > {hero.SHARP_MIN}"
    )

    sha_blurry = _save_frame(tmp_path, blurry_raw)
    sha_sharp = _save_frame(tmp_path, sharp_raw)

    with Session() as s:
        _, vid = _add_source_video(s)
        cid = _add_cluster(s)
        fr_blurry = _add_detection_frame(s, vid, sha_blurry)
        fr_sharp = _add_detection_frame(s, vid, sha_sharp)
        # Blurry face gets HIGHER score×area (0.99, 200×200 = 40000) → ranks first
        fid_blurry = _add_face(s, vid, fr_blurry, cid,
                                det_score=0.99, bbox=[50.0, 50.0, 250.0, 250.0])
        # Sharp face has lower score×area (0.80, 100×100 = 10000) → ranks second
        fid_sharp = _add_face(s, vid, fr_sharp, cid,
                               det_score=0.80, bbox=[10.0, 10.0, 110.0, 110.0])
        clust = s.get(FaceCluster, cid)
        result = hero.pick_hero(s, clust)
        assert result is not None
        face_id, sha = result
        assert face_id == fid_sharp, (
            f"Expected sharp runner-up (id={fid_sharp}) to win over blurry (id={fid_blurry})"
        )
        s.commit()


# ---------------------------------------------------------------------------
# Test 3: bbox at frame edge is clamped without exception
# ---------------------------------------------------------------------------

def test_bbox_at_frame_edge_is_clamped(tmp_path, monkeypatch):
    monkeypatch.setattr(hero, "DATA_DIR", tmp_path)
    eng, Session = _make_db(tmp_path)

    img = _sharp_img(300, 300)
    sha = _save_frame(tmp_path, img)

    with Session() as s:
        _, vid = _add_source_video(s)
        cid = _add_cluster(s)
        frid = _add_detection_frame(s, vid, sha)
        # bbox hugging (0,0) — top-left corner
        fid = _add_face(s, vid, frid, cid, bbox=[0.0, 0.0, 50.0, 50.0])
        clust = s.get(FaceCluster, cid)
        result = hero.pick_hero(s, clust)
        assert result is not None, "Should return a hero even for edge bbox"
        face_id, art_sha = result
        art_path = artifact_path(tmp_path, ArtifactKind.HERO, art_sha)
        assert art_path.exists(), "Hero artifact must be written to disk"
        decoded = cv2.imread(str(art_path))
        assert decoded is not None, "Hero artifact must be a valid image"
        h, w = decoded.shape[:2]
        assert max(h, w) <= 768
        # Crop must be within original frame bounds (no negative or oversized coords used)
        assert h > 0 and w > 0
        s.commit()


# ---------------------------------------------------------------------------
# Test 4: quality_flags filter falls back to all faces when none are good
# ---------------------------------------------------------------------------

def test_quality_filter_falls_back_to_all_faces(tmp_path, monkeypatch):
    monkeypatch.setattr(hero, "DATA_DIR", tmp_path)
    eng, Session = _make_db(tmp_path)

    img = _sharp_img(300, 300)
    sha = _save_frame(tmp_path, img)

    with Session() as s:
        _, vid = _add_source_video(s)
        cid = _add_cluster(s)
        frid = _add_detection_frame(s, vid, sha)
        # Both faces have quality_flags != 0 (blurry + small)
        fid1 = _add_face(s, vid, frid, cid, quality_flags=3, det_score=0.90)
        fid2 = _add_face(s, vid, frid, cid, quality_flags=1, det_score=0.80)
        clust = s.get(FaceCluster, cid)
        result = hero.pick_hero(s, clust)
        assert result is not None, "Should return a hero even when all quality_flags != 0"
        face_id, sha_out = result
        assert face_id in {fid1, fid2}
        s.commit()


# ---------------------------------------------------------------------------
# Test 5: no faces → None
# ---------------------------------------------------------------------------

def test_no_faces_returns_none(tmp_path, monkeypatch):
    monkeypatch.setattr(hero, "DATA_DIR", tmp_path)
    eng, Session = _make_db(tmp_path)

    with Session() as s:
        _, vid = _add_source_video(s)
        cid = _add_cluster(s)
        clust = s.get(FaceCluster, cid)
        result = hero.pick_hero(s, clust)
        assert result is None, "Empty cluster should return None"
        s.commit()


# ---------------------------------------------------------------------------
# Test 6: compute_cluster_heroes populates and skips already-done
# ---------------------------------------------------------------------------

def test_compute_cluster_heroes_populates_and_skips_done(tmp_path, monkeypatch):
    monkeypatch.setattr(hero, "DATA_DIR", tmp_path)
    eng, Session = _make_db(tmp_path)

    img = _sharp_img(300, 300)
    sha_img = _save_frame(tmp_path, img)

    with Session() as s:
        _, vid = _add_source_video(s)
        # Two unreviewed clusters, each with one face
        cid1 = _add_cluster(s, status="unreviewed")
        cid2 = _add_cluster(s, status="unreviewed")
        # A third cluster that is NOT unreviewed — should be skipped
        cid3 = _add_cluster(s, status="approved")
        frid = _add_detection_frame(s, vid, sha_img)
        _add_face(s, vid, frid, cid1)
        _add_face(s, vid, frid, cid2)
        _add_face(s, vid, frid, cid3)
        s.commit()

    with Session() as s:
        done = hero.compute_cluster_heroes(s)
        assert done == 2, f"Expected 2 heroes computed, got {done}"
        # Both unreviewed clusters should now have hero_sha
        c1 = s.get(FaceCluster, cid1)
        c2 = s.get(FaceCluster, cid2)
        c3 = s.get(FaceCluster, cid3)
        assert c1.hero_sha is not None
        assert c2.hero_sha is not None
        assert c3.hero_sha is None, "Non-unreviewed cluster must not get a hero"
        assert c1.hero_face_id is not None, "hero_face_id must be set on first populated cluster"
        assert c2.hero_face_id is not None, "hero_face_id must be set on second populated cluster"
        sha1 = c1.hero_sha
        hfid1 = c1.hero_face_id
        s.commit()

    # Second call: heroes already set → returns 0 and leaves sha unchanged
    with Session() as s:
        done2 = hero.compute_cluster_heroes(s)
        assert done2 == 0, "Second pass should skip already-done clusters"
        c1_again = s.get(FaceCluster, cid1)
        assert c1_again.hero_sha == sha1, "hero_sha must not change on second pass"
        assert c1_again.hero_face_id == hfid1, "hero_face_id must not change on second pass"
        s.commit()


# ---------------------------------------------------------------------------
# Test 7: missing frame artifact falls to next candidate
# ---------------------------------------------------------------------------

def test_missing_frame_artifact_falls_to_next_candidate(tmp_path, monkeypatch):
    monkeypatch.setattr(hero, "DATA_DIR", tmp_path)
    eng, Session = _make_db(tmp_path)

    # Only save a real image for the second (fallback) face
    img = _sharp_img(300, 300)
    sha_real = _save_frame(tmp_path, img)
    # Fake sha for the first face's frame — the file won't exist on disk
    sha_fake = "0" * 64

    with Session() as s:
        _, vid = _add_source_video(s)
        cid = _add_cluster(s)
        # High-scoring face pointing to a non-existent artifact
        fr_missing = _add_detection_frame(s, vid, sha_fake)
        fid_missing = _add_face(s, vid, fr_missing, cid,
                                 det_score=0.99, bbox=[10.0, 10.0, 110.0, 110.0])
        # Lower-scoring face with a real stored artifact
        fr_real = _add_detection_frame(s, vid, sha_real)
        fid_real = _add_face(s, vid, fr_real, cid,
                              det_score=0.70, bbox=[10.0, 10.0, 110.0, 110.0])
        clust = s.get(FaceCluster, cid)
        result = hero.pick_hero(s, clust)
        assert result is not None, "Should fall back to the next candidate"
        face_id, sha = result
        assert face_id == fid_real, (
            f"Expected fallback face (id={fid_real}) to win when top candidate's frame is missing"
        )
        s.commit()


# ---------------------------------------------------------------------------
# Test 8: when ALL candidates are blurry, pick_hero returns the sharpest one
# ---------------------------------------------------------------------------

def test_all_blurry_picks_sharpest_of_k(tmp_path, monkeypatch):
    """When every candidate is below SHARP_MIN, pick_hero must return the face
    from the LESS blurry frame (the one with higher Laplacian variance).

    Two distinct blur levels:
      - light-blurry:  GaussianBlur(31,31, sigma=12)  — moderately blurry
      - heavy-blurry:  GaussianBlur applied twice with (61,61, sigma=30) — very blurry

    Pre-flight: both crop variances < SHARP_MIN, and var(light) > var(heavy).
    """
    monkeypatch.setattr(hero, "DATA_DIR", tmp_path)
    eng, Session = _make_db(tmp_path)

    # Build two blurry images with clearly different blur levels (600×600 for reliability)
    base = _sharp_img(600, 600)
    light_blurry = cv2.GaussianBlur(base, (31, 31), 12)
    heavy_blurry = cv2.GaussianBlur(base, (61, 61), 30)
    heavy_blurry = cv2.GaussianBlur(heavy_blurry, (61, 61), 30)  # applied twice

    # --- Pre-flight: measure variance after JPEG round-trip (same as hero.py does) ---
    def _roundtrip_var(img: np.ndarray) -> float:
        ok, buf = cv2.imencode(".jpg", img)
        assert ok
        reloaded = cv2.imdecode(np.frombuffer(buf.tobytes(), np.uint8), cv2.IMREAD_COLOR)
        gray = cv2.cvtColor(reloaded, cv2.COLOR_BGR2GRAY)
        return float(cv2.Laplacian(gray, cv2.CV_64F).var())

    var_light = _roundtrip_var(light_blurry)
    var_heavy = _roundtrip_var(heavy_blurry)

    assert var_light < hero.SHARP_MIN, (
        f"Fixture error: light-blurry variance={var_light:.2f} not < SHARP_MIN={hero.SHARP_MIN}"
    )
    assert var_heavy < hero.SHARP_MIN, (
        f"Fixture error: heavy-blurry variance={var_heavy:.2f} not < SHARP_MIN={hero.SHARP_MIN}"
    )
    assert var_light > var_heavy, (
        f"Fixture error: light-blurry variance={var_light:.2f} should be > "
        f"heavy-blurry variance={var_heavy:.2f}"
    )

    sha_light = _save_frame(tmp_path, light_blurry)
    sha_heavy = _save_frame(tmp_path, heavy_blurry)

    with Session() as s:
        _, vid = _add_source_video(s)
        cid = _add_cluster(s)
        fr_heavy = _add_detection_frame(s, vid, sha_heavy)
        fr_light = _add_detection_frame(s, vid, sha_light)
        # Give heavy-blurry face a HIGHER score×area so it ranks first in candidates
        fid_heavy = _add_face(s, vid, fr_heavy, cid,
                               det_score=0.99, bbox=[50.0, 50.0, 250.0, 250.0])
        # Light-blurry face has lower score×area — ranks second
        fid_light = _add_face(s, vid, fr_light, cid,
                               det_score=0.70, bbox=[10.0, 10.0, 110.0, 110.0])
        clust = s.get(FaceCluster, cid)
        result = hero.pick_hero(s, clust)
        assert result is not None, (
            "pick_hero must return a hero even when all candidates are blurry"
        )
        face_id, art_sha = result
        assert face_id == fid_light, (
            f"Expected the less-blurry face (id={fid_light}, var={var_light:.2f}) to win "
            f"over heavier-blurry face (id={fid_heavy}, var={var_heavy:.2f})"
        )
        art_path = artifact_path(tmp_path, ArtifactKind.HERO, art_sha)
        assert art_path.exists(), "Hero artifact must be written to disk"
        decoded = cv2.imread(str(art_path))
        assert decoded is not None, "Hero artifact must be a valid image"
        s.commit()
