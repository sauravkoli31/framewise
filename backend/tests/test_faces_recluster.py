import os
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster
from framewise.contracts.embeddings import embedding_vector, l2_normalize
from framewise.faces.cluster import recluster
from framewise.faces.cluster_config import CLUSTER_COS
from framewise.faces.core import greedy_threshold_labels
from framewise.faces.similarity import load_face_matrix_with_video


def _seed_groups(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
    centers = [np.array([1.0]+[0.0]*511), np.array([0.0,1.0]+[0.0]*510)]
    idx = 0
    for c in centers:
        for k in range(4):                       # 4 faces per group
            jit = c + 0.02*np.random.RandomState(idx).randn(512)
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                       crop_sha=f"{idx:064d}", embedding=embedding_vector(l2_normalize(jit.astype(np.float32))),
                       quality_flags=0, aligned=True)); idx += 1
    # one far outlier -> HDBSCAN noise
    out = l2_normalize(np.array([0.0,0.0,1.0]+[0.0]*509, dtype=np.float32))
    s.add(Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
               crop_sha=f"{idx:064d}", embedding=embedding_vector(out), quality_flags=0, aligned=True))
    s.flush()


def test_recluster_forms_two_persons_and_leaves_noise(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        _seed_groups(s); s.commit()
        recluster(s, min_cluster_size=3); s.commit()
        # two provisional people, each with 4 faces
        people = list(s.scalars(select(Person)))
        assert len(people) == 2
        sizes = sorted(s.scalar(select(func.count()).select_from(Face).where(Face.person_id == p.id)) for p in people)
        assert sizes == [4, 4]
        # the outlier stays unassigned (noise)
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id.is_(None))) == 1
        # one FaceCluster per person, status unreviewed, has a medoid
        clusters = list(s.scalars(select(FaceCluster)))
        assert len(clusters) == 2
        assert all(c.status == "unreviewed" and c.size == 4 and c.medoid_face_ids for c in clusters)


def _look(i: int) -> np.ndarray:
    """Unit vector for the i-th 'look' of one identity. L_i = sqrt(.4)*common +
    sqrt(.6)*distinct_i, so any two looks share cosine 0.40 — below CLUSTER_COS
    (0.45), the way one person's frontal/profile/lit modes sit in real videos."""
    v = np.zeros(512)
    v[0] = np.sqrt(0.4)
    v[i + 1] = np.sqrt(0.6)
    return l2_normalize(v.astype(np.float32))


def _seed_multilook_identity(s, n_videos=2, n_looks=3, per_look=4):
    """One TRUE identity across `n_videos` videos, each showing `n_looks`
    distinct appearance modes (mutually cosine 0.40). Single-stage greedy at
    CLUSTER_COS splits each look into its own cluster (intra-video
    fragmentation); two-stage's lenient intra pass + per-video averaging
    consolidates them. Returns the total face count seeded."""
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    looks = [_look(i) for i in range(n_looks)]
    rng = np.random.RandomState(0)
    idx = 0
    for vi in range(n_videos):
        v = Video(source_id=src.id, abs_path=f"/v{vi}", content_hash=f"h{vi}",
                  filename=f"v{vi}"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha=f"{vi:064d}")
        s.add(fr); s.flush()
        for L in looks:
            for _ in range(per_look):           # tight faces around each look
                emb = l2_normalize((L + 0.01 * rng.randn(512)).astype(np.float32))
                s.add(Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox=[0.0, 0.0, 1.0, 1.0],
                           det_score=0.9, crop_sha=f"{idx:064d}",
                           embedding=embedding_vector(emb), quality_flags=0, aligned=True))
                idx += 1
    s.flush()
    return idx


def test_two_stage_recluster_consolidates_multilook_identity(tmp_path):
    # The whole point of two-stage: one person whose appearance varies within a
    # video must end up as ONE person, not one-per-look. Single-stage fragments
    # this fixture; two-stage must consolidate it.
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        total = _seed_multilook_identity(s); s.commit()
        # Sanity: single-stage greedy on the same matrix fragments the identity.
        ids, _vids, mat = load_face_matrix_with_video(s, Face.person_id.is_(None))
        single = greedy_threshold_labels(mat, threshold=CLUSTER_COS, min_cluster_size=2)
        assert len(set(single) - {-1}) >= 2, "fixture should fragment under single-stage"
        # Two-stage recluster consolidates to exactly ONE person holding all faces.
        recluster(s, min_cluster_size=2); s.commit()
        people = list(s.scalars(select(Person)))
        assert len(people) == 1
        assert s.scalar(select(func.count()).select_from(Face)
                        .where(Face.person_id == people[0].id)) == total


def test_recluster_is_idempotent_and_churn_free(tmp_path):
    # re-running recluster must not create new people or move any already-assigned
    # face (person_id is authoritative; recluster only touches unassigned faces).
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        _seed_groups(s); s.commit()
        recluster(s, min_cluster_size=3); s.commit()
        people1 = sorted(p.id for p in s.scalars(select(Person)))
        memb1 = {f.id: f.person_id for f in s.scalars(select(Face))}
        recluster(s, min_cluster_size=3); s.commit()
        people2 = sorted(p.id for p in s.scalars(select(Person)))
        memb2 = {f.id: f.person_id for f in s.scalars(select(Face))}
        assert people2 == people1   # no new provisional people on re-run
        assert memb2 == memb1       # no assigned face moved (churn-free)
