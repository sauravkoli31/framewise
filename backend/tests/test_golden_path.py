import os
"""Golden path: a folder of face videos indexes, clusters into people, and a
named person filters the library — the whole product in one test.

Loads the real detector/embedder (slow); the suite already does this for
test_faces_recluster_realdata, so the cost is amortized.
"""
from fastapi.testclient import TestClient
from sqlalchemy import func, select

import framewise.faces.handlers as FH  # registers DETECT_FACES/EMBED/RECLUSTER
import framewise.media.handlers as H
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.contracts.enums import JobType, VideoStatus
from framewise.db.models import Base, Face, FaceCluster, Source, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.jobs import queue as q
from framewise.worker.loop import run_once


def _drain(eng, limit=3000):
    with eng.connect() as conn:
        for _ in range(limit):
            if not run_once(conn, "w1"):
                break


def test_golden_path_scan_cluster_name_filter(tmp_path, face_clip, monkeypatch):
    # The in-process worker and the API must share ONE legacy database file. The worker
    # builds its engine directly; the API builds it from FRAMEWISE_DATA_DIR. Point
    # both at <data>/framewise.db.
    data = tmp_path / "data"
    data.mkdir(parents=True)
    srcdir = tmp_path / "lib"
    srcdir.mkdir()
    monkeypatch.setattr(H, "DATA_DIR", data)
    monkeypatch.setattr(FH, "DATA_DIR", data)   # faces handler reads detection frames + writes crops here
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(data))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(srcdir))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")

    db_url = os.environ["FRAMEWISE_DATABASE_URL"]
    eng = make_engine(db_url)
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)

    # two clips of person A, one of person B -> A accumulates enough faces to cluster
    # 8s clips of a near-static looped face have too few keyframes to meet the
    # coverage floor, so detection sampling falls back to even linear sampling at
    # fps_cap=0.5 (1 frame / 2s) -> ~4 faces/clip — enough for a real per-person
    # cluster under the threshold grouping's min_cluster_size=3 (the old 3s clips
    # gave 1 face each and only "clustered" because HDBSCAN over-merged distinct
    # people — the bug this clustering change fixes).
    for face, name in [("personA_1.jpg", "a1.mp4"), ("personA_2.jpg", "a2.mp4"),
                       ("personB_1.jpg", "b1.mp4")]:
        clip = face_clip(face, name, seconds=8)
        clip.rename(srcdir / name)

    with Session() as s:
        src = Source(label="lib", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id})
        s.commit()
    _drain(eng)

    with Session() as s:
        vids = list(s.scalars(select(Video)))
        assert len(vids) == 3 and all(v.status == VideoStatus.READY.value for v in vids)
        # the real detector found and embedded faces
        assert s.scalar(select(func.count()).select_from(Face)) >= 3
        assert s.scalar(
            select(func.count()).select_from(Face).where(Face.embedding.is_not(None))) >= 3
        # clustering produced at least one group
        clusters = list(s.scalars(select(FaceCluster)))
        assert clusters, "expected at least one face cluster"
        biggest = max(clusters, key=lambda c: c.size)
        vids_in_cluster = set(s.scalars(
            select(Face.video_id).where(Face.cluster_id == biggest.id)))
        cid, cver = biggest.id, biggest.version
    assert vids_in_cluster, "the largest cluster should have member faces"

    # name it through the real API (fresh engine bound to the SAME db file)
    get_engine.cache_clear()
    client = TestClient(create_app(serve_spa=False), base_url="http://localhost",
                        raise_server_exceptions=False)
    try:
        named = client.post(f"/api/clusters/{cid}/name",
                            json={"version": cver, "name": "Astro"},
                            headers={"origin": "http://localhost"})
        assert named.status_code == 200, named.text
        pid = named.json()["data"]["person_id"]

        # the person now filters the library to exactly the videos that contain them
        listed = client.get(f"/api/videos?people={pid}").json()["data"]["items"]
        listed_ids = {v["id"] for v in listed}
        assert listed_ids == vids_in_cluster and len(listed_ids) >= 1

        # and those videos stream with HTTP range support
        one = next(iter(listed_ids))
        part = client.get(f"/api/videos/{one}/stream", headers={"Range": "bytes=0-99"})
        assert part.status_code == 206
    finally:
        get_engine.cache_clear()
