"""Tests for framewise.faces.reference_candidates — DB loader."""
import json

import numpy as np
import pytest

from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import (
    Base, Source, Video, DetectionFrame, Face, FaceCluster, Person,
)
from framewise.contracts.embeddings import pack_embedding, l2_normalize


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _setup(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _scaffold(s):
    """Create minimal Source + Video + DetectionFrame, return (video, frame)."""
    src = Source(label="s", root_path="/x")
    s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/x/a.mp4", content_hash="h1", filename="a.mp4")
    s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1.0, image_sha="a" * 64)
    s.add(fr); s.flush()
    return v, fr


def _add_face(s, video_id, frame_id, idx, emb=None, quality_flags=0,
              cluster_id=None, crop_sha=None):
    """Add a Face row; returns it."""
    if crop_sha is None:
        crop_sha = f"crop_{idx:060d}"
    blob = pack_embedding(emb) if emb is not None else None
    f = Face(
        video_id=video_id, frame_id=frame_id, det_index=idx,
        bbox="[]", det_score=0.9,
        crop_sha=crop_sha,
        embedding=blob,
        quality_flags=quality_flags,
        aligned=True,
        cluster_id=cluster_id,
    )
    s.add(f); s.flush()
    return f


def _rng_vec(seed=None):
    rng = np.random.RandomState(seed)
    return l2_normalize(rng.randn(512).astype(np.float32))


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestLoadCandidates:
    def test_basic_returns_cluster_cand(self, tmp_path):
        """A single unreviewed cluster with quality medoid faces is returned."""
        Session = _setup(tmp_path)
        with Session() as s:
            v, fr = _scaffold(s)
            emb = _rng_vec(0)
            f = _add_face(s, v.id, fr.id, 0, emb=emb, quality_flags=0)
            cluster = FaceCluster(
                size=1, status="unreviewed", version=1,
                medoid_face_ids=json.dumps([f.id]),
                hero_sha="hero" + "a" * 60,
            )
            s.add(cluster); s.flush()
            f.cluster_id = cluster.id; s.flush()
            s.commit()

        with Session() as s:
            from framewise.faces.reference_candidates import load_candidates
            cands = load_candidates(s, exclude_person_id=None)

        assert len(cands) == 1
        cand = cands[0]
        assert cand.cluster_id == cluster.id
        assert cand.version == 1
        assert cand.size == 1
        assert cand.hero_sha == cluster.hero_sha
        assert cand.medoid_vecs.shape == (1, 512)
        # Embedding round-trips
        assert np.allclose(cand.medoid_vecs[0], emb, atol=1e-5)

    def test_exclude_person_id_drops_that_persons_clusters(self, tmp_path):
        """Clusters belonging to the excluded person must be absent."""
        Session = _setup(tmp_path)
        with Session() as s:
            v, fr = _scaffold(s)
            emb = _rng_vec(1)

            person = Person(name="Alice")
            s.add(person); s.flush()

            f = _add_face(s, v.id, fr.id, 0, emb=emb, quality_flags=0)
            excl_cluster = FaceCluster(
                size=1, status="unreviewed", version=1,
                person_id=person.id,
                medoid_face_ids=json.dumps([f.id]),
            )
            s.add(excl_cluster); s.flush()

            emb2 = _rng_vec(2)
            f2 = _add_face(s, v.id, fr.id, 1, emb=emb2, quality_flags=0)
            keep_cluster = FaceCluster(
                size=1, status="unreviewed", version=1,
                medoid_face_ids=json.dumps([f2.id]),
            )
            s.add(keep_cluster); s.flush()
            s.commit()

        with Session() as s:
            from framewise.faces.reference_candidates import load_candidates
            cands = load_candidates(s, exclude_person_id=person.id)

        ids = [c.cluster_id for c in cands]
        assert excl_cluster.id not in ids
        assert keep_cluster.id in ids

    def test_only_unreviewed_clusters_included(self, tmp_path):
        """Clusters with status != 'unreviewed' must be skipped."""
        Session = _setup(tmp_path)
        with Session() as s:
            v, fr = _scaffold(s)
            emb = _rng_vec(3)
            f = _add_face(s, v.id, fr.id, 0, emb=emb, quality_flags=0)
            named_cluster = FaceCluster(
                size=1, status="named", version=1,
                medoid_face_ids=json.dumps([f.id]),
            )
            s.add(named_cluster); s.flush()
            s.commit()

        with Session() as s:
            from framewise.faces.reference_candidates import load_candidates
            cands = load_candidates(s, exclude_person_id=None)

        assert cands == []

    def test_medoid_faces_with_bad_quality_flags_excluded(self, tmp_path):
        """Faces with quality_flags != 0 must not be included in medoid_vecs.
        If no usable medoid faces remain, the cluster is skipped entirely."""
        Session = _setup(tmp_path)
        with Session() as s:
            v, fr = _scaffold(s)
            emb = _rng_vec(4)
            bad_face = _add_face(s, v.id, fr.id, 0, emb=emb, quality_flags=2)  # SMALL flag
            cluster = FaceCluster(
                size=1, status="unreviewed", version=1,
                medoid_face_ids=json.dumps([bad_face.id]),
            )
            s.add(cluster); s.flush()
            s.commit()

        with Session() as s:
            from framewise.faces.reference_candidates import load_candidates
            cands = load_candidates(s, exclude_person_id=None)

        # Cluster has no usable medoid vecs -> skipped
        assert cands == []

    def test_medoid_faces_without_embedding_excluded(self, tmp_path):
        """Medoid faces with NULL embedding must be skipped."""
        Session = _setup(tmp_path)
        with Session() as s:
            v, fr = _scaffold(s)
            # Face with quality_flags=0 but no embedding
            f = _add_face(s, v.id, fr.id, 0, emb=None, quality_flags=0)
            cluster = FaceCluster(
                size=1, status="unreviewed", version=1,
                medoid_face_ids=json.dumps([f.id]),
            )
            s.add(cluster); s.flush()
            s.commit()

        with Session() as s:
            from framewise.faces.reference_candidates import load_candidates
            cands = load_candidates(s, exclude_person_id=None)

        assert cands == []

    def test_sample_crops_at_most_4(self, tmp_path):
        """sample_crops must contain at most 4 crop_shas from medoid faces."""
        Session = _setup(tmp_path)
        with Session() as s:
            v, fr = _scaffold(s)
            face_ids = []
            for i in range(6):
                emb = _rng_vec(10 + i)
                f = _add_face(s, v.id, fr.id, i, emb=emb, quality_flags=0,
                              crop_sha=f"crop_{i:060d}")
                face_ids.append(f.id)
            cluster = FaceCluster(
                size=6, status="unreviewed", version=1,
                medoid_face_ids=json.dumps(face_ids),
            )
            s.add(cluster); s.flush()
            s.commit()

        with Session() as s:
            from framewise.faces.reference_candidates import load_candidates
            cands = load_candidates(s, exclude_person_id=None)

        assert len(cands) == 1
        assert len(cands[0].sample_crops) <= 4

    def test_video_count_distinct(self, tmp_path):
        """video_count must count distinct video_ids among all cluster faces."""
        Session = _setup(tmp_path)
        with Session() as s:
            # Two videos
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v1 = Video(source_id=src.id, abs_path="/x/a.mp4", content_hash="h1", filename="a.mp4")
            v2 = Video(source_id=src.id, abs_path="/x/b.mp4", content_hash="h2", filename="b.mp4")
            s.add(v1); s.add(v2); s.flush()
            fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1.0, image_sha="a" * 64)
            fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1.0, image_sha="b" * 64)
            s.add(fr1); s.add(fr2); s.flush()

            # Build cluster and add faces from two distinct videos
            cluster = FaceCluster(size=4, status="unreviewed", version=1)
            s.add(cluster); s.flush()

            medoid_ids = []
            emb = _rng_vec(20)
            # Two faces from v1, one from v2 (in cluster but not medoid)
            f1 = _add_face(s, v1.id, fr1.id, 0, emb=emb, quality_flags=0, cluster_id=cluster.id)
            f2 = _add_face(s, v1.id, fr1.id, 1, emb=_rng_vec(21), quality_flags=0, cluster_id=cluster.id)
            f3 = _add_face(s, v2.id, fr2.id, 0, emb=_rng_vec(22), quality_flags=0, cluster_id=cluster.id)
            medoid_ids = [f1.id, f2.id, f3.id]

            cluster.medoid_face_ids = json.dumps(medoid_ids)
            s.flush()
            s.commit()

        with Session() as s:
            from framewise.faces.reference_candidates import load_candidates
            cands = load_candidates(s, exclude_person_id=None)

        assert len(cands) == 1
        # Distinct video_ids among ALL cluster faces = 2 (v1, v2)
        assert cands[0].video_count == 2

    def test_medoid_vecs_shape_and_normalized(self, tmp_path):
        """medoid_vecs must be (M, 512) float32 and each row L2-normalized."""
        Session = _setup(tmp_path)
        with Session() as s:
            v, fr = _scaffold(s)
            embs = [_rng_vec(30 + i) for i in range(3)]
            face_ids = []
            for i, emb in enumerate(embs):
                f = _add_face(s, v.id, fr.id, i, emb=emb, quality_flags=0)
                face_ids.append(f.id)
            cluster = FaceCluster(
                size=3, status="unreviewed", version=1,
                medoid_face_ids=json.dumps(face_ids),
            )
            s.add(cluster); s.flush()
            s.commit()

        with Session() as s:
            from framewise.faces.reference_candidates import load_candidates
            cands = load_candidates(s, exclude_person_id=None)

        assert len(cands) == 1
        mat = cands[0].medoid_vecs
        assert mat.shape == (3, 512)
        assert mat.dtype == np.float32
        norms = np.linalg.norm(mat, axis=1)
        assert np.allclose(norms, 1.0, atol=1e-4)
