"""Regression tests for GitHub issue #17: two long-running job handlers never
renew their job lease, so a run that outlasts FRAMEWISE_JOB_LEASE_SECONDS gets
reclaimed by ``reclaim_orphans`` and re-run concurrently by a second worker
(double-processing).

Both handlers must heartbeat the lease periodically — mirroring
``media.handlers._scan_body`` — by calling ``queue.renew_lease`` on a side
connection every ~``_LEASE_HEARTBEAT_SECS``. These tests spy on
``queue.renew_lease`` and force the cadence so a normal-length workload crosses
it, proving the heartbeat fires. They FAIL before the fix (renew_lease is never
called) and pass after.
"""
from __future__ import annotations

import json
import os

import numpy as np
from sqlalchemy import select

import framewise.faces.handlers as FH
from framewise.contracts.embeddings import l2_normalize, embedding_vector
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import (
    Base, DetectionFrame, Face, FaceCluster, Person, PersonReference,
    ReferenceSearch, Source, Video,
)
from framewise.db.session import make_engine, make_session_factory
from framewise.media.artifacts import save_image_bytes

DIM = 512


# --- helpers ---------------------------------------------------------------

def _sharp_img(w: int, h: int) -> np.ndarray:
    """A high-frequency checkerboard so the hero sharpness gate passes."""
    import cv2  # local import: cv2 is a heavy dependency

    rng = np.random.default_rng(0)
    img = (rng.integers(0, 256, (h, w, 3), dtype=np.uint8))
    return cv2.GaussianBlur(img, (3, 3), 0)


def _save_frame(data_dir, img) -> str:
    import cv2

    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return save_image_bytes(data_dir, ArtifactKind.DETECTION, buf.tobytes())


class _FakeConn:
    """Minimal connection stand-in: the handlers only need ``.engine`` off it
    (renew_lease reads ``conn.engine`` to open its own side connection)."""

    def __init__(self, engine):
        self.engine = engine


# --- recluster_job ---------------------------------------------------------

def test_recluster_job_renews_lease(tmp_path, monkeypatch):
    """recluster_job must heartbeat the lease during its long phases (clustering,
    auto-merge, hero I/O). Force the cadence to fire on every check and spy on
    renew_lease."""
    from framewise.jobs import queue as q

    data = tmp_path / "data"
    monkeypatch.setattr("framewise.faces.hero.DATA_DIR", data)
    monkeypatch.setattr(FH, "DATA_DIR", data)
    # Force every heartbeat check to fire (default is 60s of monotonic time).
    monkeypatch.setattr(FH, "_LEASE_HEARTBEAT_SECS", -1.0, raising=False)

    calls: list = []
    monkeypatch.setattr(q, "renew_lease",
                        lambda conn, job_id, *a, **k: calls.append(job_id))

    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)

    sha_a = _save_frame(data, _sharp_img(300, 300))
    sha_b = _save_frame(data, _sharp_img(300, 300))
    rng = np.random.default_rng(7)
    base = l2_normalize(rng.standard_normal(DIM).astype(np.float32))
    emb_a = l2_normalize(base + rng.standard_normal(DIM).astype(np.float32) * 0.01)
    emb_b = l2_normalize(base + rng.standard_normal(DIM).astype(np.float32) * 0.01)

    with Session() as s:
        src = Source(label="t", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/x/v.mp4", content_hash="a" * 64,
                  filename="v.mp4"); s.add(v); s.flush()
        fr_a = DetectionFrame(video_id=v.id, ts_seconds=0.0, image_sha=sha_a)
        fr_b = DetectionFrame(video_id=v.id, ts_seconds=1.0, image_sha=sha_b)
        s.add_all([fr_a, fr_b]); s.flush()
        s.add(Face(video_id=v.id, frame_id=fr_a.id, det_index=0,
                   bbox=[10.0, 10.0, 110.0, 110.0], det_score=0.9,
                   crop_sha="b" * 64, quality_flags=0, aligned=True,
                   embedding=embedding_vector(emb_a)))
        s.add(Face(video_id=v.id, frame_id=fr_b.id, det_index=0,
                   bbox=[10.0, 10.0, 110.0, 110.0], det_score=0.85,
                   crop_sha="c" * 64, quality_flags=0, aligned=True,
                   embedding=embedding_vector(emb_b)))
        s.commit()

    with eng.connect() as conn:
        FH.recluster_job({}, {"conn": conn, "job_id": 42})
        conn.commit()

    assert calls, "recluster_job never renewed the job lease — it can be reclaimed mid-run"
    assert all(j == 42 for j in calls), f"renew_lease got wrong job_id(s): {calls}"

    # Behaviour preserved: heroes still populated on every unreviewed cluster.
    with Session() as s:
        clusters = list(s.scalars(
            select(FaceCluster).where(FaceCluster.status == "unreviewed")))
        assert clusters
        for c in clusters:
            assert c.hero_sha is not None
            assert artifact_path(data, ArtifactKind.HERO, c.hero_sha).exists()


def test_recluster_job_noop_heartbeat_without_job_id(tmp_path, monkeypatch):
    """A minimal ctx (no job_id) must not raise — renew_lease is a no-op on
    job_id=None, mirroring _scan_body's guard."""
    data = tmp_path / "data"
    monkeypatch.setattr("framewise.faces.hero.DATA_DIR", data)
    monkeypatch.setattr(FH, "DATA_DIR", data)
    monkeypatch.setattr(FH, "_LEASE_HEARTBEAT_SECS", -1.0, raising=False)

    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    with eng.connect() as conn:
        # ctx has no "job_id": must complete without error.
        FH.recluster_job({}, {"conn": conn})
        conn.commit()


# --- match_reference -------------------------------------------------------

def test_match_reference_renews_lease(tmp_path, monkeypatch):
    """match_reference must heartbeat the lease inside its chunked scan loop.
    Force the cadence + a tiny chunk so multiple iterations run, and spy on
    renew_lease."""
    from framewise.faces import reference_search_handler as mod
    from framewise.faces.reference_search_handler import match_reference
    from framewise.jobs import queue as q

    monkeypatch.setattr(mod, "_CHUNK", 1)                      # 1 face per page
    monkeypatch.setattr(mod, "_LEASE_HEARTBEAT_SECS", -1.0, raising=False)

    calls: list = []
    monkeypatch.setattr(q, "renew_lease",
                        lambda conn, job_id, *a, **k: calls.append(job_id))

    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)

    qv = l2_normalize(np.random.RandomState(0).randn(DIM).astype(np.float32))
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/x/a.mp4", content_hash="h1",
                  filename="a.mp4"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1.0, image_sha="a" * 64)
        s.add(fr); s.flush()
        person = Person(name="A"); s.add(person); s.flush()
        ref = PersonReference(person_id=person.id, status="ready",
                              embedding=embedding_vector(qv)); s.add(ref); s.flush()
        for i in range(3):
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0],
                       det_score=0.9, crop_sha=f"crop{i:059d}",
                       embedding=embedding_vector(qv), quality_flags=0, aligned=True))
        search = ReferenceSearch(person_id=person.id,
                                 reference_ids=json.dumps([ref.id]),
                                 status="pending"); s.add(search); s.flush()
        sid = search.id
        s.commit()

    match_reference({"search_id": sid}, {"conn": _FakeConn(eng), "job_id": 7})

    assert calls, "match_reference never renewed the job lease — it can be reclaimed mid-scan"
    assert all(j == 7 for j in calls), f"renew_lease got wrong job_id(s): {calls}"

    # Behaviour preserved: the search still completes.
    from sqlalchemy.orm import Session as _S
    with _S(bind=eng) as s2:
        assert s2.get(ReferenceSearch, sid).status == "ready"
