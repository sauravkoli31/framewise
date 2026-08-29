import os
"""Tests for framewise.faces.hero — hero selection, portrait crop, sharpness gate.

TDD: these tests are written BEFORE hero.py exists.
"""
import json

import cv2
import numpy as np
import pytest
from sqlalchemy import select

import framewise.faces.hero as hero
import framewise.faces.handlers as FH  # noqa: F401 — registers RECLUSTER handler
from framewise.contracts.embeddings import l2_normalize, pack_embedding, DIM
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
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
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
        aspect = w / h
        assert 0.70 <= aspect <= 0.80, f"Expected ~3:4 portrait, got w={w} h={h} ratio={aspect:.3f}"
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
# Test 9: sharpness is measured on the FACE region, not the whole portrait crop
# ---------------------------------------------------------------------------

def test_sharpness_measured_on_face_not_background(tmp_path, monkeypatch):
    """The sharpness gate must use the face sub-region, not the whole portrait crop.

    Fixture design:
    - Frame A (top candidate by score×area): sharp-noise background, but the
      face bbox region is heavily blurred → face-region var < 60, whole-crop var > 60.
    - Frame B (runner-up): entire frame including face region is sharp → face-region var > 60.

    Pre-flight assertions prove the asymmetry:
      1. Whole portrait crop of A has var > SHARP_MIN (background is sharp).
      2. Face sub-region of A has var < SHARP_MIN (face is blurry).
      3. Face sub-region of B has var > SHARP_MIN (face is sharp).

    Old (buggy) behaviour: gate sees sharp background on A → A wins.
    Correct behaviour:     gate sees blurry face on A → B (runner-up) wins.
    """
    monkeypatch.setattr(hero, "DATA_DIR", tmp_path)
    eng, Session = _make_db(tmp_path)

    H, W = 600, 600
    # Face bbox for candidate A — centred in the frame, 120×120 pixels
    bx1, by1, bx2, by2 = 240, 240, 360, 360  # face region

    # --- Build frame A: sharp noise everywhere, then blur ONLY the face bbox ---
    frame_a = RNG.integers(0, 255, (H, W, 3), dtype=np.uint8)
    face_region_a = frame_a[by1:by2, bx1:bx2].copy()
    face_region_a = cv2.GaussianBlur(face_region_a, (31, 31), 12)
    frame_a[by1:by2, bx1:bx2] = face_region_a

    # --- Build frame B: entirely sharp noise ---
    frame_b = RNG.integers(0, 255, (H, W, 3), dtype=np.uint8)

    # --- Pre-flight: measure variances via JPEG round-trip ---
    def _roundtrip(img: np.ndarray) -> np.ndarray:
        ok, buf = cv2.imencode(".jpg", img)
        assert ok
        return cv2.imdecode(np.frombuffer(buf.tobytes(), np.uint8), cv2.IMREAD_COLOR)

    def _lapvar(img: np.ndarray) -> float:
        return float(cv2.Laplacian(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())

    rt_a = _roundtrip(frame_a)
    rt_b = _roundtrip(frame_b)

    # Compute portrait box for A (mirrors _portrait_box logic with bbox [bx1,by1,bx2,by2])
    bbox_a = [float(bx1), float(by1), float(bx2), float(by2)]
    px1, py1, px2, py2 = hero._portrait_box(bbox_a, W, H)
    portrait_crop_a = rt_a[py1:py2, px1:px2]
    whole_crop_var_a = _lapvar(portrait_crop_a)

    # Face sub-region of portrait crop of A (crop-local coordinates)
    face_in_crop_a = rt_a[by1:by2, bx1:bx2]
    face_region_var_a = _lapvar(face_in_crop_a)

    # Face sub-region of B (same bbox position)
    face_in_b = rt_b[by1:by2, bx1:bx2]
    face_region_var_b = _lapvar(face_in_b)

    assert whole_crop_var_a > hero.SHARP_MIN, (
        f"Pre-flight: whole portrait crop of A should be sharp (background), "
        f"got var={whole_crop_var_a:.2f} — not > SHARP_MIN={hero.SHARP_MIN}"
    )
    assert face_region_var_a < hero.SHARP_MIN, (
        f"Pre-flight: face region of A should be blurry, "
        f"got var={face_region_var_a:.2f} — not < SHARP_MIN={hero.SHARP_MIN}"
    )
    assert face_region_var_b > hero.SHARP_MIN, (
        f"Pre-flight: face region of B should be sharp, "
        f"got var={face_region_var_b:.2f} — not > SHARP_MIN={hero.SHARP_MIN}"
    )

    sha_a = _save_frame(tmp_path, frame_a)
    sha_b = _save_frame(tmp_path, frame_b)

    with Session() as s:
        _, vid = _add_source_video(s)
        cid = _add_cluster(s)
        fr_a = _add_detection_frame(s, vid, sha_a)
        fr_b = _add_detection_frame(s, vid, sha_b)
        # Candidate A: higher score×area (0.99, 120×120 = 14400 * 0.99 ≈ 14256)
        fid_a = _add_face(s, vid, fr_a, cid,
                           det_score=0.99, bbox=bbox_a)
        # Candidate B: lower score×area (0.70, 100×100 = 10000 * 0.70 = 7000)
        fid_b = _add_face(s, vid, fr_b, cid,
                           det_score=0.70, bbox=[10.0, 10.0, 110.0, 110.0])
        clust = s.get(FaceCluster, cid)
        result = hero.pick_hero(s, clust)
        assert result is not None
        face_id, art_sha = result
        assert face_id == fid_b, (
            f"Expected sharp-faced runner-up (id={fid_b}) to win because "
            f"candidate A has blurry face region (face_var={face_region_var_a:.2f}) "
            f"even though its whole-crop var ({whole_crop_var_a:.2f}) > SHARP_MIN. "
            f"Got face_id={face_id}."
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


# ---------------------------------------------------------------------------
# Test 10: recluster_job populates heroes for every resulting cluster
# ---------------------------------------------------------------------------

def test_recluster_job_populates_heroes(tmp_path, monkeypatch):
    """After recluster_job finishes, every unreviewed cluster must have hero_sha set
    and the hero artifact file must exist on disk.

    Arrange: two faces with similar (but distinct) embeddings + real detection-frame
    JPEG artifacts in the test data dir. The embeddings are close enough for
    recluster() to group them into a single cluster (cosine similarity >> threshold).
    Run the RECLUSTER handler via its direct callable (mirroring
    test_faces_recluster_handler_automerge.py). Assert hero_sha is set on every
    resulting unreviewed cluster and the artifact files exist.

    Must FAIL before compute_cluster_heroes is wired into recluster_job.
    """
    data = tmp_path / "data"
    monkeypatch.setattr(hero, "DATA_DIR", data)
    monkeypatch.setattr(FH, "DATA_DIR", data)

    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)

    # Build two sharp detection-frame JPEG artifacts
    img_a = _sharp_img(300, 300)
    img_b = _sharp_img(300, 300)
    sha_a = _save_frame(data, img_a)
    sha_b = _save_frame(data, img_b)

    # Two embeddings that are very similar (will be grouped by recluster)
    rng = np.random.default_rng(7)
    base_vec = l2_normalize(rng.standard_normal(DIM).astype(np.float32))
    # Perturb slightly — cosine similarity will be ~0.999 >> CLUSTER_COS (0.45)
    emb_a = l2_normalize(base_vec + rng.standard_normal(DIM).astype(np.float32) * 0.01)
    emb_b = l2_normalize(base_vec + rng.standard_normal(DIM).astype(np.float32) * 0.01)

    with Session() as s:
        src = Source(label="test", root_path="/tmp/test")
        s.add(src); s.flush()
        vid = Video(source_id=src.id, abs_path="/tmp/test/v.mp4",
                    content_hash="a" * 64, filename="v.mp4")
        s.add(vid); s.flush()
        fr_a = DetectionFrame(video_id=vid.id, ts_seconds=0.0, image_sha=sha_a)
        fr_b = DetectionFrame(video_id=vid.id, ts_seconds=1.0, image_sha=sha_b)
        s.add_all([fr_a, fr_b]); s.flush()
        # Faces with embeddings, quality_flags=0, person_id=None (so recluster picks them up)
        fa = Face(video_id=vid.id, frame_id=fr_a.id, det_index=0,
                  bbox=json.dumps([10.0, 10.0, 110.0, 110.0]),
                  det_score=0.9, crop_sha="b" * 64, quality_flags=0,
                  aligned=True, embedding=pack_embedding(emb_a))
        fb = Face(video_id=vid.id, frame_id=fr_b.id, det_index=0,
                  bbox=json.dumps([10.0, 10.0, 110.0, 110.0]),
                  det_score=0.85, crop_sha="c" * 64, quality_flags=0,
                  aligned=True, embedding=pack_embedding(emb_b))
        s.add_all([fa, fb]); s.commit()

    # Run the RECLUSTER handler directly (same pattern as automerge test)
    with eng.connect() as conn:
        FH.recluster_job({}, {"conn": conn})
        conn.commit()

    with Session() as s:
        clusters = list(s.scalars(
            select(FaceCluster).where(FaceCluster.status == "unreviewed")))
        assert len(clusters) >= 1, "recluster must produce at least one cluster from similar embeddings"
        for c in clusters:
            assert c.hero_sha is not None, (
                f"Cluster {c.id} has hero_sha=None after recluster_job")
            assert c.hero_face_id is not None, (
                f"Cluster {c.id} has hero_face_id=None after recluster_job")
            art = artifact_path(data, ArtifactKind.HERO, c.hero_sha)
            assert art.exists(), (
                f"Hero artifact {art} missing for cluster {c.id} after recluster_job")


# ---------------------------------------------------------------------------
# Test 11 (issue #23): a cluster with all-unreadable candidate frames is marked
# hero_failed after one pass and SKIPPED (not re-attempted) on the next pass.
# ---------------------------------------------------------------------------

def test_hero_failed_marks_and_skips_on_next_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(hero, "DATA_DIR", tmp_path)
    eng, Session = _make_db(tmp_path)

    with Session() as s:
        _, vid = _add_source_video(s)
        cid = _add_cluster(s, status="unreviewed")
        # Detection frame whose artifact was never written -> cv2.imread returns None
        frid = _add_detection_frame(s, vid, "0" * 64)
        _add_face(s, vid, frid, cid, det_score=0.9)
        s.commit()

    # First pass: pick_hero returns None (unreadable) -> cluster is marked hero_failed
    with Session() as s:
        done = hero.compute_cluster_heroes(s)
        assert done == 0, "no hero can be computed from an unreadable frame"
        c = s.get(FaceCluster, cid)
        assert c.hero_failed is True, "unreadable-candidate cluster must be marked hero_failed"
        assert c.hero_sha is None
        s.commit()

    # Second pass: the failed cluster must be SKIPPED — no imread attempt at all.
    calls = {"imread": 0}
    real_imread = cv2.imread

    def _spy(path, *a, **k):
        calls["imread"] += 1
        return real_imread(path, *a, **k)

    monkeypatch.setattr(hero.cv2, "imread", _spy)
    with Session() as s:
        done2 = hero.compute_cluster_heroes(s)
        assert done2 == 0
        assert calls["imread"] == 0, "hero_failed cluster must not be re-attempted (no imread)"
        s.commit()


# ---------------------------------------------------------------------------
# Test 12 (issue #23): a detection frame shared across clusters in one pass is
# decoded only once (per-pass image cache).
# ---------------------------------------------------------------------------

def test_pass_decodes_shared_frame_once(tmp_path, monkeypatch):
    monkeypatch.setattr(hero, "DATA_DIR", tmp_path)
    eng, Session = _make_db(tmp_path)

    img = _sharp_img(400, 400)
    sha = _save_frame(tmp_path, img)  # one shared detection frame for two clusters

    with Session() as s:
        _, vid = _add_source_video(s)
        c1 = _add_cluster(s, status="unreviewed")
        c2 = _add_cluster(s, status="unreviewed")
        frid = _add_detection_frame(s, vid, sha)
        _add_face(s, vid, frid, c1, det_score=0.9)
        _add_face(s, vid, frid, c2, det_score=0.9)
        s.commit()

    calls = {"imread": 0}
    real_imread = cv2.imread

    def _spy(path, *a, **k):
        calls["imread"] += 1
        return real_imread(path, *a, **k)

    monkeypatch.setattr(hero.cv2, "imread", _spy)
    with Session() as s:
        done = hero.compute_cluster_heroes(s)
        assert done == 2, "both clusters should get a hero"
        s.commit()
    assert calls["imread"] == 1, "the shared detection frame must be decoded only once per pass"


# ---------------------------------------------------------------------------
# Test 13 (issue #23): batching/caching does not change WHICH hero is picked.
# The sharpness fallback (blurry top candidate -> sharp runner-up) must select
# the exact same face and produce the exact same hero_sha through the batched
# compute_cluster_heroes pass as a direct pick_hero call.
# ---------------------------------------------------------------------------

def test_batched_selection_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(hero, "DATA_DIR", tmp_path)
    eng, Session = _make_db(tmp_path)

    blurry_raw = _blurry_img(600, 600)
    sharp_raw = _sharp_img(600, 600)
    sha_blurry = _save_frame(tmp_path, blurry_raw)
    sha_sharp = _save_frame(tmp_path, sharp_raw)

    with Session() as s:
        _, vid = _add_source_video(s)
        cid = _add_cluster(s, status="unreviewed")
        fr_blurry = _add_detection_frame(s, vid, sha_blurry)
        fr_sharp = _add_detection_frame(s, vid, sha_sharp)
        # Blurry face ranks first by score×area; sharp face is the runner-up.
        _add_face(s, vid, fr_blurry, cid, det_score=0.99, bbox=[50.0, 50.0, 250.0, 250.0])
        fid_sharp = _add_face(s, vid, fr_sharp, cid, det_score=0.80, bbox=[10.0, 10.0, 110.0, 110.0])
        s.commit()

    # Baseline: a direct pick_hero call. It does not persist hero_sha, so the
    # cluster stays eligible for the compute pass below.
    with Session() as s:
        clust = s.get(FaceCluster, cid)
        baseline = hero.pick_hero(s, clust)
        assert baseline is not None
        base_face, base_sha = baseline
        assert base_face == fid_sharp, "baseline should pick the sharp runner-up"
        s.rollback()

    # Same cluster selected through the batched compute pass: identical result.
    with Session() as s:
        done = hero.compute_cluster_heroes(s)
        assert done == 1
        c = s.get(FaceCluster, cid)
        assert c.hero_face_id == base_face, "batched pass must pick the same (sharp) face"
        assert c.hero_sha == base_sha, "batched pass must produce the identical hero_sha"
        assert c.hero_failed is False
        s.commit()
