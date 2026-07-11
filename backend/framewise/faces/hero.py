"""Hero selection: a high-res portrait of the face that best represents a cluster.

Candidates = the cluster's quality_flags==0 faces (fallback: all of them),
ranked by det_score * bbox_area. The crop is cut from the stored 1280px
detection frame, expanded to a 3:4 portrait with headroom, and saved as a
content-addressed ArtifactKind.HERO jpeg. A Laplacian-variance gate walks down
the top-K so a blurry top pick doesn't become the hero — sharpness is measured
on the face bbox sub-region (resized to FACE_SHARP_DIM×FACE_SHARP_DIM for
scale-invariant comparison), falling back to the whole crop only for degenerate
bboxes. No new ML model: the detector confidence IS the signal (spec 2026-06-11)."""
import json
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.config import get_settings
from framewise.contracts.enums import ClusterStatus
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import DetectionFrame, Face, FaceCluster
from framewise.media.artifacts import save_image_bytes

DATA_DIR: Path = get_settings().data_dir
TOP_K = 5
EXPAND = 2.2        # crop width = bbox width * EXPAND
HEADROOM = 0.12     # shift the crop up by this fraction of its height
SHARP_MIN = 60.0    # Laplacian variance floor (same scale as quality.BLUR_MIN)
MAX_DIM = 768       # cap the longest crop side
FACE_SHARP_DIM = 112  # fixed size for face sub-region sharpness measurement (matches quality.py)


def _bbox_area(face: Face) -> float:
    x1, y1, x2, y2 = json.loads(face.bbox)
    return max(0.0, x2 - x1) * max(0.0, y2 - y1)


def _candidates(s: Session, cluster_id: int, k: int = TOP_K) -> list[Face]:
    faces = list(s.scalars(select(Face).where(Face.cluster_id == cluster_id)))
    good = [f for f in faces if f.quality_flags == 0] or faces
    return sorted(good, key=lambda f: f.det_score * _bbox_area(f), reverse=True)[:k]


def _portrait_box(bbox: list[float], fw: int, fh: int) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = bbox
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    w = min((x2 - x1) * EXPAND, float(fw))
    h = min(w * 4.0 / 3.0, float(fh))
    w = min(w, h * 3.0 / 4.0)            # keep 3:4 when height got clamped
    cy -= h * HEADROOM
    left = min(max(cx - w / 2.0, 0.0), fw - w)
    top = min(max(cy - h / 2.0, 0.0), fh - h)
    return int(left), int(top), int(left + w), int(top + h)


def _face_sharpness(img: np.ndarray, bbox: list[float], portrait_origin: tuple[int, int],
                    scale: float) -> float:
    """Compute Laplacian variance on the face bbox sub-region of the (possibly resized) crop.

    Args:
        img:             The portrait crop (after optional MAX_DIM resize).
        bbox:            Original bbox [bx1, by1, bx2, by2] in full-frame coordinates.
        portrait_origin: (x1, y1) of the portrait box in full-frame coordinates (pre-resize).
        scale:           The resize factor applied to the crop (1.0 if no resize).

    Returns the variance measured on a FACE_SHARP_DIM×FACE_SHARP_DIM patch, falling back to
    the whole-crop variance if the face sub-region is degenerate (zero area after clamping).
    """
    bx1, by1, bx2, by2 = bbox
    ox, oy = portrait_origin
    ch, cw = img.shape[:2]

    # Translate bbox to crop-local coordinates and apply resize scale
    fx1 = int(max(0, round((bx1 - ox) * scale)))
    fy1 = int(max(0, round((by1 - oy) * scale)))
    fx2 = int(min(cw, round((bx2 - ox) * scale)))
    fy2 = int(min(ch, round((by2 - oy) * scale)))

    if fx2 <= fx1 or fy2 <= fy1:
        # Degenerate face region — fall back to whole-crop variance
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return float(cv2.Laplacian(gray, cv2.CV_64F).var())

    face_patch = img[fy1:fy2, fx1:fx2]
    face_patch = cv2.resize(face_patch, (FACE_SHARP_DIM, FACE_SHARP_DIM))
    gray = cv2.cvtColor(face_patch, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _encode_crop(img: np.ndarray, bbox: list[float]) -> tuple[float, bytes] | None:
    fh, fw = img.shape[:2]
    x1, y1, x2, y2 = _portrait_box(bbox, fw, fh)
    crop = img[y1:y2, x1:x2]
    if crop.size == 0:
        return None
    scale = 1.0
    if max(crop.shape[:2]) > MAX_DIM:
        scale = MAX_DIM / max(crop.shape[:2])
        crop = cv2.resize(crop, (max(1, round(crop.shape[1] * scale)), max(1, round(crop.shape[0] * scale))))
    sharp = _face_sharpness(crop, bbox, (x1, y1), scale)
    ok, buf = cv2.imencode(".jpg", crop, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    if not ok:
        return None
    return sharp, buf.tobytes()


def pick_hero(s: Session, cluster: FaceCluster) -> tuple[int, str] | None:
    """Best (face_id, hero_sha) for the cluster, or None if nothing usable."""
    best: tuple[float, int, bytes] | None = None
    for f in _candidates(s, cluster.id):
        fr = s.get(DetectionFrame, f.frame_id)
        if fr is None:
            continue
        img = cv2.imread(str(artifact_path(DATA_DIR, ArtifactKind.DETECTION, fr.image_sha)))
        if img is None:
            continue   # purged/unreadable frame -> next candidate (spec failure chain)
        enc = _encode_crop(img, json.loads(f.bbox))
        if enc is None:
            continue
        sharp, raw = enc
        if sharp >= SHARP_MIN:
            return f.id, save_image_bytes(DATA_DIR, ArtifactKind.HERO, raw)
        if best is None or sharp > best[0]:
            best = (sharp, f.id, raw)
    if best is None:
        return None
    return best[1], save_image_bytes(DATA_DIR, ArtifactKind.HERO, best[2])


def compute_cluster_heroes(s: Session,
                           heartbeat: Callable[[], None] | None = None,
                           commit_every: int | None = None) -> int:
    """Eager pass over unreviewed clusters missing a hero (recluster job tail).

    ``heartbeat`` (if given) is called once per cluster so a long-running caller
    (recluster_job) can renew its job lease between clusters — this is the
    longest I/O phase, so a single pass can outlast the lease. No-op when None.

    ``commit_every`` (if given) commits every N processed clusters so a long
    hero-I/O pass doesn't hold the backend's write lock for its whole duration
    (issue #7: on SQLite the reserved write lock would otherwise starve other
    jobs). Off by default (None) so existing callers are unchanged; the caller
    owns the final commit for any tail heroes after the last N boundary. Clusters
    are materialized up front so committing mid-pass can't invalidate the cursor."""
    done = 0
    clusters = list(s.scalars(
        select(FaceCluster).where(FaceCluster.status == ClusterStatus.UNREVIEWED.value,
                                  FaceCluster.hero_sha.is_(None))))
    for i, c in enumerate(clusters, start=1):
        res = pick_hero(s, c)
        if res is not None:
            c.hero_face_id, c.hero_sha = res
            done += 1
        if commit_every is not None and i % commit_every == 0:
            s.commit()
        if heartbeat is not None:
            heartbeat()
    return done
