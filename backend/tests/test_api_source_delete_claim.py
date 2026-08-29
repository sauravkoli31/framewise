import os
"""DELETE /sources/{id} lease renewal (mid-purge reclaim regression).

BUG: the route claimed DELETING under a fixed 600s lease and ran the whole purge
with NO on_chunk callback — a purge that outran the lease was reset to idle by
``source_ops.reclaim_stale_ops`` MID-PURGE, letting a concurrent scan/rebuild
race the in-flight deletes. The route now passes a per-chunk fence that
re-asserts/renews the DELETING claim after every committed chunk (the same
own-or-unowned CAS pattern as rebuild_handler) and aborts with 409 the moment
the claim is lost.
"""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import func, select

import framewise.api.routers.sources as sources_router
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, DetectionFrame, Face, Source, Video
from framewise.db.session import make_session_factory
from framewise.sources import source_ops


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", os.environ["FRAMEWISE_DATABASE_URL"])
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "m")); (tmp_path / "m").mkdir()
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed_with_faces(eng, n_faces=6):
    """A source with one video, one frame and several faces so a chunk_size=1
    purge fires the per-chunk fence many times."""
    with make_session_factory(eng)() as s:
        src = Source(label="A", root_path="/a"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a/v", content_hash="h",
                  filename="a.mp4")
        s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a" * 64)
        s.add(fr); s.flush()
        for i in range(n_faces):
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox=[0.0, 0.0, 1.0, 1.0],
                       det_score=0.9, crop_sha=f"{i:064d}", quality_flags=0,
                       aligned=True))
        s.commit()
        return src.id


def test_delete_renews_deleting_claim_each_chunk(monkeypatch, tmp_path):
    """The route must pass an on_chunk fence into purge_source_derived, and each
    fence call must RENEW the DELETING lease (not leave the fixed claim-time
    lease), so reclaim_stale_ops never frees the source while the request is
    alive. We step source_ops' clock so each renewal writes a strictly later
    lease, and force chunk_size=1 so the fence fires per row."""
    client, eng = _client(monkeypatch, tmp_path)
    h = {"origin": "http://localhost"}
    try:
        sid = _seed_with_faces(eng)

        # Deterministic, strictly-increasing clock for lease writes.
        base = datetime(2030, 1, 1, tzinfo=timezone.utc)
        ticks = {"n": 0}

        def _stepping_now():
            ticks["n"] += 1
            return base + timedelta(seconds=ticks["n"])

        monkeypatch.setattr(source_ops, "_utcnow", _stepping_now)

        real_purge = sources_router.purge_source_derived
        leases: list[tuple[str | None, str | None]] = []

        def _observing_purge(session, source_id, **kw):
            on_chunk = kw.get("on_chunk")
            assert on_chunk is not None, \
                "delete route must pass the per-chunk ownership fence"

            def _probe():
                on_chunk()  # the route's fence: re-assert + renew, commits
                with make_session_factory(eng)() as s2:
                    src = s2.get(Source, source_id)
                    leases.append((src.op_worker_id, src.op_lease_until))

            kw["on_chunk"] = _probe
            kw["chunk_size"] = 1
            return real_purge(session, source_id, **kw)

        monkeypatch.setattr(sources_router, "purge_source_derived",
                            _observing_purge)

        r = client.request("DELETE", f"/api/sources/{sid}", headers=h)
        assert r.status_code == 200 and r.json()["data"]["deleted"] is True

        assert len(leases) >= 2, "fence must fire on every committed chunk"
        assert all(w == f"api-delete-{sid}" for w, _ in leases), \
            "the DELETING op must stay owned by the delete request across chunks"
        stamps = [lease for _, lease in leases]
        assert all(x is not None for x in stamps)
        assert stamps[-1] > stamps[0], \
            "the lease must be RENEWED across chunks, not left at claim time"
        assert stamps == sorted(stamps)

        with make_session_factory(eng)() as s:
            assert s.get(Source, sid) is None
            assert s.scalar(select(func.count()).select_from(Face)) == 0
    finally:
        get_engine.cache_clear()


def test_delete_aborts_409_when_claim_lost_mid_purge(monkeypatch, tmp_path):
    """If the DELETING op is taken away mid-purge (the exact shape a stale-op
    reclaim / operator force-clear leaves), the next per-chunk fence must abort
    the purge within ONE chunk and the route must answer 409 — the Source row
    survives and no further derived row is deleted under the lost claim."""
    client, eng = _client(monkeypatch, tmp_path)
    h = {"origin": "http://localhost"}
    try:
        sid = _seed_with_faces(eng)

        def _remaining() -> int:
            with make_session_factory(eng)() as s:
                return (s.scalar(select(func.count()).select_from(Face))
                        + s.scalar(select(func.count()).select_from(DetectionFrame))
                        + s.scalar(select(func.count()).select_from(Video)))

        real_purge = sources_router.purge_source_derived
        state = {"chunks": 0, "count_after_steal": None}

        def _stealing_purge(session, source_id, **kw):
            on_chunk = kw.get("on_chunk")
            assert on_chunk is not None

            def _steal_then_fence():
                state["chunks"] += 1
                if state["chunks"] == 1:
                    # Simulate the reclaim: reset the op to idle on a separate
                    # connection AFTER the first committed chunk.
                    with make_session_factory(eng)() as s2:
                        source_ops.force_clear(s2, source_id)
                        s2.commit()
                    state["count_after_steal"] = _remaining()
                on_chunk()  # the route's fence — must now raise (claim lost)

            kw["on_chunk"] = _steal_then_fence
            kw["chunk_size"] = 1
            return real_purge(session, source_id, **kw)

        monkeypatch.setattr(sources_router, "purge_source_derived",
                            _stealing_purge)

        r = client.request("DELETE", f"/api/sources/{sid}", headers=h)
        assert r.status_code == 409, \
            f"lost claim must abort with 409, got {r.status_code}: {r.text}"
        assert r.json()["error"]["code"] == "delete_conflict"

        assert state["count_after_steal"] is not None, "steal never happened"
        assert _remaining() == state["count_after_steal"], \
            "purge kept deleting rows after the DELETING claim was lost"
        with make_session_factory(eng)() as s:
            assert s.get(Source, sid) is not None, \
                "the Source row must survive an aborted delete"
    finally:
        get_engine.cache_clear()
