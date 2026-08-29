"""End-to-end smoke test: POST /people/searches → match_reference handler → GET result → confirm.

No real ML: embeddings are hand-crafted unit vectors.  The handler is called
directly against the test engine (same pattern as test_reference_search_handler.py).
"""
from __future__ import annotations

import json

import numpy as np
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import l2_normalize, embedding_vector
from framewise.db.models import (
    DetectionFrame, Face, FaceCluster, PersonReference, ReferenceSearch, Source, Video,
)
from framewise.db.session import make_session_factory

from ._helpers import make_client


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _unit_vec(axis: int) -> np.ndarray:
    """Return a unit vector with mass on a single axis (L2-normalised)."""
    v = np.zeros(512, dtype=np.float32)
    v[axis] = 1.0
    return l2_normalize(v)


def _ctx(engine):
    """Minimal ctx that the MATCH_REFERENCE handler reads (ctx['conn'].engine)."""
    class _FakeConn:
        def __init__(self, eng):
            self.engine = eng
    return {"conn": _FakeConn(engine)}


def _clear():
    from framewise.api.deps import get_engine
    get_engine.cache_clear()


# ---------------------------------------------------------------------------
# Smoke test
# ---------------------------------------------------------------------------

def test_search_smoke_end_to_end(monkeypatch, tmp_path):
    """Full search pipeline: create → handler → poll → confirm → frozen snapshot."""
    from framewise.faces.reference_search_handler import match_reference

    client, eng = make_client(monkeypatch, tmp_path)
    try:
        query_vec = _unit_vec(0)  # the "person's" embedding

        # ------------------------------------------------------------------ seed
        with make_session_factory(eng)() as s:
            # Source + Video
            src = Source(label="test-src", root_path="/fake")
            s.add(src)
            s.flush()
            v = Video(
                source_id=src.id,
                abs_path="/fake/clip.mp4",
                content_hash="abc123",
                filename="clip.mp4",
            )
            s.add(v)
            s.flush()

            # DetectionFrame (required FK for Face)
            fr = DetectionFrame(video_id=v.id, ts_seconds=1.0, image_sha="a" * 64)
            s.add(fr)
            s.flush()

            # Cluster (unreviewed; no person attached yet)
            cluster = FaceCluster(status="unreviewed", version=1, size=1)
            s.add(cluster)
            s.flush()

            # Face whose embedding matches the query vector
            crop = "f" * 64
            face = Face(
                video_id=v.id,
                frame_id=fr.id,
                det_index=0,
                bbox=[0.0, 0.0, 1.0, 1.0],
                det_score=0.95,
                crop_sha=crop,
                embedding=embedding_vector(query_vec),
                quality_flags=0,
                aligned=True,
                cluster_id=cluster.id,
                ignored=False,
            )
            s.add(face)
            s.flush()

            # Wire medoid so rank_clusters_for_references sees this face
            cluster.medoid_face_ids = json.dumps([face.id])
            cluster_id = cluster.id
            cluster_version = cluster.version

            # PersonReference (ready, embedding == query_vec)
            ref = PersonReference(
                status="ready",
                embedding=embedding_vector(query_vec),
                crop_sha="r" * 64,
            )
            s.add(ref)
            s.flush()
            ref_id = ref.id

            s.commit()

        # ------------------------------------------------------------------ POST /people/searches
        r_create = client.post("/api/people/searches", json={"reference_ids": [ref_id]})
        assert r_create.status_code == 200, r_create.text
        create_data = r_create.json()["data"]
        search_id = create_data["search_id"]
        assert create_data["status"] == "pending"
        assert create_data["deduped"] is False

        # ------------------------------------------------------------------ run the handler
        # Advance the ReferenceSearch row to status=pending so the handler picks it up.
        # (The POST already inserted it as pending; we just need the id from the DB.)
        with Session(bind=eng) as s:
            row = s.get(ReferenceSearch, search_id)
            assert row is not None, "ReferenceSearch row missing after POST"

        match_reference({"search_id": search_id}, _ctx(eng))

        # ------------------------------------------------------------------ GET /people/searches/{id} → ready
        r_poll = client.get(f"/api/people/searches/{search_id}")
        assert r_poll.status_code == 200, r_poll.text
        poll_data = r_poll.json()["data"]

        assert poll_data["status"] == "ready", (
            f"expected ready, got {poll_data['status']!r} "
            f"(failure_reason={poll_data.get('failure_reason')!r})"
        )
        result = poll_data["result"]
        assert result is not None, "result must not be None when status==ready"

        # counts.videos >= 1 (our seeded video should be matched)
        assert result["counts"]["videos"] >= 1, (
            f"expected >=1 video match, got {result['counts']}"
        )
        # references.usable == 1 (the one ready reference with an embedding)
        assert result["references"]["usable"] == 1, (
            f"expected references.usable==1, got {result['references']}"
        )

        # ------------------------------------------------------------------ CONFIRM: POST /people
        r_create_person = client.post("/api/people", json={
            "name": "Smoke Person",
            "reference_ids": [ref_id],
            "cluster_ids": [cluster_id],
            "versions": [cluster_version],
            "set_cover": True,
        })
        assert r_create_person.status_code == 200, r_create_person.text
        person_data = r_create_person.json()["data"]
        assert "id" in person_data
        assert person_data["name"] == "Smoke Person"
        person_id = person_data["id"]

        # The cluster's faces should now be person-assigned and locked
        with Session(bind=eng) as s:
            f = s.get(Face, face.id)
            assert f.person_id == person_id, "face not assigned to new person"
            assert f.locked is True, "face not locked after confirm"

        # ------------------------------------------------------------------ Frozen snapshot: GET again
        # The search result must NOT change after the confirm (it is a stored JSON blob,
        # not recomputed on each request).
        r_poll2 = client.get(f"/api/people/searches/{search_id}")
        assert r_poll2.status_code == 200, r_poll2.text
        poll_data2 = r_poll2.json()["data"]

        assert poll_data2["status"] == "ready", "status changed after confirm"
        assert poll_data2["result"] == result, (
            "search result was recomputed or mutated after confirm — must be a frozen snapshot"
        )

    finally:
        _clear()
