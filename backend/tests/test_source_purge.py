import os
import json
import pytest
from pathlib import Path
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import (Base, Source, Video, PreviewFrame, DetectionFrame,
                                  Face, WatchHistory, FaceConstraint, FaceCluster, Person, Job, JobLog)
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.sources.service import purge_source, SourceError


def _session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _write_artifact(data_dir: Path, kind: ArtifactKind, sha: str):
    p = artifact_path(data_dir, kind, sha); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x"); return p


def _seed_two_sources(s, data_dir):
    """Source A (video va) and B (vb). A shared crop sha (dedup) used by a face in
    BOTH. A Person spanning both (a face from A and a face from B). A's exclusive
    thumb. Returns ids + artifact paths for assertions."""
    a = Source(label="A", root_path="/a"); b = Source(label="B", root_path="/b"); s.add_all([a, b]); s.flush()
    va = Video(source_id=a.id, abs_path="/a/v", content_hash="ha", filename="a.mp4", thumbnail_sha="ab"*32)
    vb = Video(source_id=b.id, abs_path="/b/v", content_hash="hb", filename="b.mp4", thumbnail_sha="ba"*32)
    s.add_all([va, vb]); s.flush()
    fra = DetectionFrame(video_id=va.id, ts_seconds=1, image_sha="d"*64)
    frb = DetectionFrame(video_id=vb.id, ts_seconds=1, image_sha="e"*64); s.add_all([fra, frb]); s.flush()
    person = Person(name="Shared"); s.add(person); s.flush()
    cluster = FaceCluster(person_id=person.id, size=2, status="unreviewed", version=1); s.add(cluster); s.flush()
    # A: a face with the SHARED crop sha + an EXCLUSIVE crop sha; B: a face with the SHARED crop sha
    shared, excl = "c"*64, "f"*64
    fa = Face(video_id=va.id, frame_id=fra.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9, crop_sha=shared,
              quality_flags=0, aligned=True, person_id=person.id, cluster_id=cluster.id)
    fa2 = Face(video_id=va.id, frame_id=fra.id, det_index=1, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9, crop_sha=excl,
               quality_flags=0, aligned=True, person_id=person.id, cluster_id=cluster.id)
    fb = Face(video_id=vb.id, frame_id=frb.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9, crop_sha=shared,
              quality_flags=0, aligned=True, person_id=person.id, cluster_id=cluster.id)
    s.add_all([fa, fa2, fb]); s.flush()
    person.cover_face_id = fa.id   # cover points at an A face (will be deleted)
    s.add(WatchHistory(video_id=va.id, position_s=5))
    s.add(Job(type="probe", payload=json.dumps({"video_id": va.id}), status="done"))
    s.add(JobLog(job_id=1, video_id=va.id, kind="probe", level="info", message="x"))
    s.flush()
    # write artifact files
    for kind, sha in [(ArtifactKind.THUMB, "ab"*32), (ArtifactKind.THUMB, "ba"*32),
                      (ArtifactKind.DETECTION, "d"*64), (ArtifactKind.DETECTION, "e"*64),
                      (ArtifactKind.CROP, shared), (ArtifactKind.CROP, excl)]:
        _write_artifact(data_dir, kind, sha)
    s.commit()
    return {"a": a.id, "b": b.id, "va": va.id, "vb": vb.id, "person": person.id,
            "cluster": cluster.id, "fb": fb.id, "shared": shared, "excl": excl}


def test_delete_source_purges_only_its_data(tmp_path):
    data = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        ids = _seed_two_sources(s, data)
        counts = purge_source(s, ids["a"], data, keep_source=False); s.commit()

        # A is gone
        assert s.get(Source, ids["a"]) is None
        assert s.scalar(select(func.count()).select_from(Video).where(Video.source_id == ids["a"])) == 0
        assert s.scalar(select(func.count()).select_from(Face).where(Face.video_id == ids["va"])) == 0
        assert s.scalar(select(func.count()).select_from(WatchHistory).where(WatchHistory.video_id == ids["va"])) == 0
        assert s.scalar(select(func.count()).select_from(JobLog).where(JobLog.video_id == ids["va"])) == 0
        assert s.scalar(select(func.count()).select_from(Job)) == 0  # the only job referenced va

        # B is intact
        assert s.get(Source, ids["b"]) is not None
        assert s.get(Video, ids["vb"]) is not None
        assert s.get(Face, ids["fb"]) is not None

        # the shared Person survives (still has B's face); its cover (an A face) was nulled
        person = s.get(Person, ids["person"])
        assert person is not None and person.cover_face_id is None
        assert s.get(FaceCluster, ids["cluster"]) is not None  # cluster still has B's face

        # shared crop file kept (B still references it); A's exclusive crop + A's thumb + A's frame deleted
        assert artifact_path(data, ArtifactKind.CROP, ids["shared"]).exists()
        assert not artifact_path(data, ArtifactKind.CROP, ids["excl"]).exists()
        assert not artifact_path(data, ArtifactKind.THUMB, "ab"*32).exists()
        assert artifact_path(data, ArtifactKind.THUMB, "ba"*32).exists()       # B's thumb kept
        assert not artifact_path(data, ArtifactKind.DETECTION, "d"*64).exists()
        assert counts["videos"] == 1 and counts["crops"] == 1 and counts["thumbnails"] == 1


def test_delete_orphans_person_when_not_shared(tmp_path):
    data = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        a = Source(label="A", root_path="/a"); s.add(a); s.flush()
        v = Video(source_id=a.id, abs_path="/a/v", content_hash="h", filename="a.mp4"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        p = Person(name="Solo"); s.add(p); s.flush()
        cl = FaceCluster(person_id=p.id, size=1, status="unreviewed", version=1); s.add(cl); s.flush()
        s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha="c"*64, quality_flags=0, aligned=True, person_id=p.id, cluster_id=cl.id))
        s.commit()
        purge_source(s, a.id, data, keep_source=False); s.commit()
        assert s.get(Person, p.id) is None and s.get(FaceCluster, cl.id) is None  # orphan removed


def test_rescan_keeps_source_and_purges_videos(tmp_path):
    data = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        a = Source(label="A", root_path="/a"); s.add(a); s.flush()
        s.add(Video(source_id=a.id, abs_path="/a/v", content_hash="h", filename="a.mp4")); s.commit()
        purge_source(s, a.id, data, keep_source=True); s.commit()
        assert s.get(Source, a.id) is not None                       # source kept
        assert s.scalar(select(func.count()).select_from(Video)) == 0  # its videos purged


def test_purge_missing_source_raises(tmp_path):
    Session = _session(tmp_path)
    with Session() as s:
        with pytest.raises(SourceError):
            purge_source(s, 999, tmp_path / "data", keep_source=False)


def test_purge_deletes_face_constraints(tmp_path):
    """Regression: purge must delete FaceConstraints touching the source's faces
    via a SELECT subquery, not a materialized face-id list. A large library has
    tens of thousands of faces, and `.in_(python_list)` binds one parameter each,
    overflowing legacy database's limit ("too many SQL variables") — the bug this guards."""
    data = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        a = Source(label="A", root_path="/a"); s.add(a); s.flush()
        v = Video(source_id=a.id, abs_path="/a/v", content_hash="h", filename="a.mp4"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="d"*64); s.add(fr); s.flush()
        f1 = Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                  crop_sha="c"*64, quality_flags=0, aligned=True)
        f2 = Face(video_id=v.id, frame_id=fr.id, det_index=1, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                  crop_sha="e"*64, quality_flags=0, aligned=True)
        s.add_all([f1, f2]); s.flush()
        s.add(FaceConstraint(face_a=f1.id, face_b=f2.id, type="CANNOT")); s.commit()

        assert s.scalar(select(func.count()).select_from(FaceConstraint)) == 1
        purge_source(s, a.id, data, keep_source=True); s.commit()   # rebuild path
        assert s.scalar(select(func.count()).select_from(FaceConstraint)) == 0


# ---------------------------------------------------------------------------
# Hero artifact purge tests
# ---------------------------------------------------------------------------

def test_purge_source_removes_exclusive_hero_artifact(tmp_path):
    """Purging a source whose cluster becomes orphaned must delete the hero artifact
    when no other cluster references that hero_sha (exclusive hero).

    Mirrors the crop-purge semantics: unlink only if no surviving FaceCluster row
    references the sha.
    """
    data = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        src = Source(label="A", root_path="/a"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a/v", content_hash="h", filename="a.mp4")
        s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="d" * 64)
        s.add(fr); s.flush()
        hero_sha = "a1" * 32  # valid lowercase hex, 64 chars
        p = Person(name="Solo"); s.add(p); s.flush()
        cl = FaceCluster(person_id=p.id, size=1, status="unreviewed", version=1,
                         hero_sha=hero_sha, hero_face_id=None)
        s.add(cl); s.flush()
        s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                   det_score=0.9, crop_sha="c" * 64, quality_flags=0,
                   aligned=True, person_id=p.id, cluster_id=cl.id))
        s.flush()
        # Write the hero artifact
        _write_artifact(data, ArtifactKind.HERO, hero_sha)
        s.commit()

        hero_path = artifact_path(data, ArtifactKind.HERO, hero_sha)
        assert hero_path.exists(), "Pre-condition: hero artifact must exist before purge"

        counts = purge_source(s, src.id, data, keep_source=False)
        s.commit()

        assert not hero_path.exists(), (
            "Hero artifact must be deleted when its cluster is orphaned and no "
            "other cluster references the sha"
        )
        assert counts.get("heroes", 0) == 1, (
            f"purge_source should report 1 hero deleted, got counts={counts}"
        )


def test_purge_source_keeps_shared_hero_artifact(tmp_path):
    """A hero_sha referenced by BOTH a purged cluster (source A) and a surviving
    cluster (source B) must NOT be deleted — cross-source content-address dedup.

    Mirrors the crop-purge 'shared sha' semantics exactly.
    """
    data = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        a = Source(label="A", root_path="/a")
        b = Source(label="B", root_path="/b")
        s.add_all([a, b]); s.flush()
        va = Video(source_id=a.id, abs_path="/a/v", content_hash="ha", filename="a.mp4")
        vb = Video(source_id=b.id, abs_path="/b/v", content_hash="hb", filename="b.mp4")
        s.add_all([va, vb]); s.flush()
        fra = DetectionFrame(video_id=va.id, ts_seconds=1, image_sha="d" * 64)
        frb = DetectionFrame(video_id=vb.id, ts_seconds=1, image_sha="e" * 64)
        s.add_all([fra, frb]); s.flush()

        shared_hero_sha = "fa" * 32  # valid lowercase hex, 64 chars; shared by two clusters

        pa = Person(name="PersonA"); pb = Person(name="PersonB")
        s.add_all([pa, pb]); s.flush()
        # Cluster A: will be orphaned after source A purge
        cl_a = FaceCluster(person_id=pa.id, size=1, status="unreviewed", version=1,
                           hero_sha=shared_hero_sha)
        # Cluster B: survives — same hero_sha (shared portrait, content-addressed)
        cl_b = FaceCluster(person_id=pb.id, size=1, status="unreviewed", version=1,
                           hero_sha=shared_hero_sha)
        s.add_all([cl_a, cl_b]); s.flush()

        s.add(Face(video_id=va.id, frame_id=fra.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                   det_score=0.9, crop_sha="c" * 64, quality_flags=0,
                   aligned=True, person_id=pa.id, cluster_id=cl_a.id))
        s.add(Face(video_id=vb.id, frame_id=frb.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
                   det_score=0.9, crop_sha="d" * 64, quality_flags=0,
                   aligned=True, person_id=pb.id, cluster_id=cl_b.id))
        s.flush()
        _write_artifact(data, ArtifactKind.HERO, shared_hero_sha)
        s.commit()

        hero_path = artifact_path(data, ArtifactKind.HERO, shared_hero_sha)
        assert hero_path.exists(), "Pre-condition: shared hero artifact must exist"

        purge_source(s, a.id, data, keep_source=False)
        s.commit()

        assert hero_path.exists(), (
            "Shared hero artifact must NOT be deleted while cluster B still references it"
        )
        # Cluster B must still be alive
        assert s.get(FaceCluster, cl_b.id) is not None
