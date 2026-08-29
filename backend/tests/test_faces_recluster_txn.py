import os
"""Issue #7: recluster_job must NOT hold the backend write lock for the whole
pipeline. It now commits BETWEEN the heavy phases (recluster / auto_merge /
hero-I/O) so the SQLite reserved write lock is released between them, and on
Postgres serializes with a SESSION-scoped advisory lock (survives the commits)
released in a finally.

These tests pin:
  1. commit is called MORE THAN ONCE per recluster_job run (was exactly 1),
     proving the write lock is released between phases, AND the final
     cluster/person/hero/video state is still correct.
  2. On the postgresql dialect the handler issues pg_advisory_lock at the start
     and pg_advisory_unlock at the end (session-scoped lock+unlock lifecycle).
"""
import json

import cv2
import numpy as np
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session as OrmSession

import framewise.faces.handlers as FH
import framewise.faces.hero as hero
from framewise.contracts.embeddings import DIM, l2_normalize, pack_embedding
from framewise.contracts.enums import VideoStatus
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import (
    Base,
    DetectionFrame,
    Face,
    FaceCluster,
    Person,
    Source,
    Video,
)
from framewise.db.session import make_engine, make_session_factory
from framewise.media.artifacts import save_image_bytes

RNG = np.random.default_rng(123)


def _sharp_frame(data_dir) -> str:
    """Store a sharp (high Laplacian variance) DETECTION jpeg; return its sha."""
    img = RNG.integers(0, 255, (300, 300, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return save_image_bytes(data_dir, ArtifactKind.DETECTION, buf.tobytes())


def _unit(axis: int) -> np.ndarray:
    v = np.zeros(DIM, dtype=np.float32)
    v[axis] = 1.0
    return v


def _seed_two_identities(Session, data_dir):
    """One CLUSTERING video with two near-orthogonal identities (2 faces each),
    each face on its own real detection frame so hero selection can run. Returns
    (video_id, n_faces)."""
    n_faces = 0
    with Session() as s:
        src = Source(label="s", root_path="/x")
        s.add(src)
        s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a",
                  status=VideoStatus.CLUSTERING.value)
        s.add(v)
        s.flush()
        idx = 0
        for axis in (0, 1):                      # two orthogonal identities
            base = _unit(axis)
            for _ in range(2):
                emb = l2_normalize(base + RNG.standard_normal(DIM).astype(np.float32) * 0.01)
                sha = _sharp_frame(data_dir)
                fr = DetectionFrame(video_id=v.id, ts_seconds=float(idx), image_sha=sha)
                s.add(fr)
                s.flush()
                s.add(Face(video_id=v.id, frame_id=fr.id, det_index=idx,
                           bbox=json.dumps([10.0, 10.0, 110.0, 110.0]),
                           det_score=0.9, crop_sha=f"{idx:064d}",
                           embedding=pack_embedding(emb), quality_flags=0, aligned=True))
                idx += 1
                n_faces += 1
        vid = v.id
        s.commit()
    return vid, n_faces


def test_recluster_job_splits_transaction_and_state_is_correct(tmp_path, monkeypatch):
    """recluster_job commits more than once (was 1) so the write lock is released
    between phases, and the final clusters/persons/heroes/video status are right."""
    data = tmp_path / "data"
    monkeypatch.setattr(FH, "DATA_DIR", data)
    monkeypatch.setattr(hero, "DATA_DIR", data)
    # Force the hero phase to commit once per cluster so its periodic-commit path
    # is exercised too (not just the between-phase commits).
    monkeypatch.setattr(FH, "_HERO_COMMIT_EVERY", 1)

    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    vid, n_faces = _seed_two_identities(Session, data)

    # Count Session.commit calls DURING the handler run only (patch after seeding).
    commits = {"n": 0}
    orig_commit = OrmSession.commit

    def counting_commit(self):
        commits["n"] += 1
        return orig_commit(self)

    monkeypatch.setattr(OrmSession, "commit", counting_commit)

    with eng.connect() as conn:
        FH.recluster_job({}, {"conn": conn})
        conn.commit()

    assert commits["n"] > 1, (
        f"recluster_job must commit more than once (was exactly 1 before issue #7); "
        f"got {commits['n']}")

    # Final state: two provisional persons + two unreviewed clusters, each with a
    # real hero artifact on disk, and the video flipped CLUSTERING -> READY.
    monkeypatch.setattr(OrmSession, "commit", orig_commit)   # restore for reads
    with Session() as s:
        assert s.scalar(select(func.count()).select_from(Person)) == 2
        clusters = list(s.scalars(
            select(FaceCluster).where(FaceCluster.status == "unreviewed")))
        assert len(clusters) == 2
        for c in clusters:
            assert c.hero_sha is not None and c.hero_face_id is not None
            assert artifact_path(data, ArtifactKind.HERO, c.hero_sha).exists()
        # every seeded face assigned to a person
        assert s.scalar(select(func.count()).select_from(Face)
                        .where(Face.person_id.is_not(None))) == n_faces
        assert s.get(Video, vid).status == VideoStatus.READY.value


def test_recluster_job_uses_session_scoped_advisory_lock_on_pg_dialect(tmp_path, monkeypatch):
    """On the postgresql dialect, recluster_job acquires pg_advisory_lock at the
    start and releases it with pg_advisory_unlock at the end (session-scoped
    lock+unlock — the lifecycle that keeps serialization across the new commits).

    We run against SQLite with the two advisory-lock functions registered as
    no-op recorders and the dialect NAME forced to 'postgresql' so the PG branch
    fires without a real Postgres — mirroring how test_recluster_lock_pg.py pins
    the lock primitive, but exercising the handler's lock lifecycle end-to-end."""
    data = tmp_path / "data"
    monkeypatch.setattr(FH, "DATA_DIR", data)
    monkeypatch.setattr(hero, "DATA_DIR", data)

    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    calls: list[tuple[str, int]] = []

    @event.listens_for(eng, "connect")
    def _register_pg_stubs(dbapi_conn, _rec):   # noqa: ANN001
        dbapi_conn.create_function(
            "pg_advisory_lock", 1, lambda k: calls.append(("lock", int(k))) or 1)
        dbapi_conn.create_function(
            "pg_advisory_unlock", 1, lambda k: calls.append(("unlock", int(k))) or 1)

    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    _seed_two_identities(Session, data)

    # Make the handler take its postgresql branch (only .name is read; the actual
    # SQLite compiler/driver is untouched, so all real SQL still runs on SQLite).
    monkeypatch.setattr(eng.dialect, "name", "postgresql")

    with eng.connect() as conn:
        assert conn.dialect.name == "postgresql"
        FH.recluster_job({}, {"conn": conn})
        conn.commit()

    assert calls, "handler did not issue any advisory-lock call on the pg dialect"
    assert calls[0] == ("lock", FH.RECLUSTER_LOCK_KEY), "must acquire the lock first"
    assert calls[-1] == ("unlock", FH.RECLUSTER_LOCK_KEY), "must release the lock last"
    assert [c[0] for c in calls].count("lock") == 1
    assert [c[0] for c in calls].count("unlock") == 1

    # Sanity: the pipeline still produced correct output through the PG branch.
    with Session() as s:
        assert s.scalar(select(func.count()).select_from(Person)) == 2
        assert s.scalar(select(func.count()).select_from(FaceCluster)
                        .where(FaceCluster.status == "unreviewed")) == 2
