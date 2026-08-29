"""Tests for framewise.faces.reference_search_handler — MATCH_REFERENCE handler.

Critical contract: all ReferenceSearch writes must be COMMITTED (not just
flushed) so a freshly-opened Session can observe them.  Each test that checks
persistence reopens a new Session before asserting.
"""
from __future__ import annotations

import json
import os

import numpy as np
import pytest

from framewise.contracts.embeddings import l2_normalize, embedding_vector
from framewise.db.models import (
    Base, Face, FaceCluster, Person, PersonReference, ReferenceSearch, Source,
    DetectionFrame, Video,
)
from framewise.db.session import make_engine, make_session_factory
from sqlalchemy.orm import Session


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _rng_vec(seed: int) -> np.ndarray:
    rng = np.random.RandomState(seed)
    return l2_normalize(rng.randn(512).astype(np.float32))


def _setup(tmp_path):
    """Create a fresh legacy database DB and return (engine, SessionFactory)."""
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def _scaffold_source_video(s) -> tuple:
    """Add a Source + Video + DetectionFrame; return (video, frame)."""
    src = Source(label="s", root_path="/x")
    s.add(src)
    s.flush()
    v = Video(source_id=src.id, abs_path="/x/a.mp4", content_hash="h1", filename="a.mp4")
    s.add(v)
    s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1.0, image_sha="a" * 64)
    s.add(fr)
    s.flush()
    return v, fr


def _add_face(s, video_id, frame_id, det_index, emb=None, cluster_id=None,
              quality_flags=0, ignored=False):
    blob = embedding_vector(emb) if emb is not None else None
    crop = f"crop_{det_index:060d}"
    f = Face(
        video_id=video_id,
        frame_id=frame_id,
        det_index=det_index,
        bbox=[0.0, 0.0, 1.0, 1.0],
        det_score=0.9,
        crop_sha=crop,
        embedding=blob,
        quality_flags=quality_flags,
        aligned=True,
        cluster_id=cluster_id,
        ignored=ignored,
    )
    s.add(f)
    s.flush()
    return f


# ---------------------------------------------------------------------------
# ctx helper: wrap engine in a minimal ctx dict that the handler consumes
# ---------------------------------------------------------------------------

def _ctx(engine):
    """Return a ctx dict whose conn.engine == engine (handler reads ctx["conn"].engine)."""

    class _FakeConn:
        def __init__(self, eng):
            self.engine = eng

    return {"conn": _FakeConn(engine)}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestMatchReference:
    def test_happy_path_writes_ready_and_commits(self, tmp_path):
        """Handler writes status=ready with video+cluster results and COMMITS.

        Persistence is verified by reopening a fresh Session AFTER the handler
        returns — if only a flush happened, the fresh session would see the
        pre-run state.
        """
        from framewise.faces.reference_search_handler import match_reference

        eng, SF = _setup(tmp_path)

        query_vec = _rng_vec(0)          # the "person" we're searching for
        orth_vec = _rng_vec(1)           # orthogonal-ish vector (below REF_FLOOR)

        with SF() as s:
            v, fr = _scaffold_source_video(s)

            person = Person(name="Alice")
            s.add(person)
            s.flush()

            # PersonReference with query embedding
            ref = PersonReference(
                person_id=person.id,
                status="ready",
                embedding=embedding_vector(query_vec),
            )
            s.add(ref)
            s.flush()

            # Cluster (unreviewed) whose medoid is the query_vec face
            cluster = FaceCluster(
                status="unreviewed",
                version=1,
                size=2,
                medoid_face_ids=None,   # filled below after adding faces
            )
            s.add(cluster)
            s.flush()

            # Two faces: one close to query, one orthogonal
            f_strong = _add_face(s, v.id, fr.id, 0, emb=query_vec,
                                 cluster_id=cluster.id, quality_flags=0)
            f_orth = _add_face(s, v.id, fr.id, 1, emb=orth_vec,
                               cluster_id=cluster.id, quality_flags=0)

            cluster.medoid_face_ids = json.dumps([f_strong.id])

            search = ReferenceSearch(
                person_id=person.id,
                reference_ids=json.dumps([ref.id]),
                status="pending",
            )
            s.add(search)
            s.flush()
            sid = search.id
            s.commit()

        # Run handler
        match_reference({"search_id": sid}, _ctx(eng))

        # FRESH session to prove commit visibility
        with Session(bind=eng) as s2:
            row = s2.get(ReferenceSearch, sid)
            assert row.status == "ready", f"expected ready, got {row.status!r}"
            # The database shortlist excludes the face below the result floor;
            # progress counts exactly reranked candidates, not the whole library.
            assert row.scanned == row.total == 1
            result = json.loads(row.result)

        # Videos: the video should appear with tier "strong"
        assert any(v["video_id"] == 1 for v in result["videos"])
        assert result["videos"][0]["tier"] == "strong"

        # Clusters: the unreviewed cluster should appear with tier "strong"
        assert len(result["clusters"]) >= 1
        assert result["clusters"][0]["tier"] == "strong"

        # References meta
        assert result["references"] == {"usable": 1, "total": 1}

    def test_no_query_fails(self, tmp_path):
        """When all PersonReferences have NULL embedding, status must be 'failed'
        with failure_reason='no_query'."""
        from framewise.faces.reference_search_handler import match_reference

        eng, SF = _setup(tmp_path)

        with SF() as s:
            person = Person(name="Bob")
            s.add(person)
            s.flush()

            ref = PersonReference(
                person_id=person.id,
                status="ready",
                embedding=None,   # <-- NULL embedding: no_query path
            )
            s.add(ref)
            s.flush()

            search = ReferenceSearch(
                person_id=person.id,
                reference_ids=json.dumps([ref.id]),
                status="pending",
            )
            s.add(search)
            s.flush()
            sid = search.id
            s.commit()

        match_reference({"search_id": sid}, _ctx(eng))

        with Session(bind=eng) as s2:
            row = s2.get(ReferenceSearch, sid)
            assert row.status == "failed"
            assert row.failure_reason == "no_query"

    def test_zero_faces_library(self, tmp_path):
        """With no Face rows in the DB the handler should finish cleanly:
        status=ready, total==0, scanned==0 — no divide-by-zero."""
        from framewise.faces.reference_search_handler import match_reference

        eng, SF = _setup(tmp_path)

        query_vec = _rng_vec(2)

        with SF() as s:
            person = Person(name="Carol")
            s.add(person)
            s.flush()

            ref = PersonReference(
                person_id=person.id,
                status="ready",
                embedding=embedding_vector(query_vec),
            )
            s.add(ref)
            s.flush()

            search = ReferenceSearch(
                person_id=person.id,
                reference_ids=json.dumps([ref.id]),
                status="pending",
            )
            s.add(search)
            s.flush()
            sid = search.id
            s.commit()

        match_reference({"search_id": sid}, _ctx(eng))

        with Session(bind=eng) as s2:
            row = s2.get(ReferenceSearch, sid)
            assert row.status == "ready"
            assert row.total == 0
            assert row.scanned == 0
            result = json.loads(row.result)
            assert result["counts"]["videos"] == 0

    def test_exception_marks_failed(self, tmp_path, monkeypatch):
        """If an exception is raised mid-scan, status must become 'failed'
        with failure_reason='error' (not stuck at 'running').

        A Face row is added so the scan loop body (where best_scores is called)
        is actually entered; without faces the while-loop exits immediately and
        best_scores would never be reached.
        """
        from framewise.faces import reference_search_handler as mod
        from framewise.faces.reference_search_handler import match_reference

        eng, SF = _setup(tmp_path)

        query_vec = _rng_vec(3)

        with SF() as s:
            v, fr = _scaffold_source_video(s)

            person = Person(name="Dave")
            s.add(person)
            s.flush()

            ref = PersonReference(
                person_id=person.id,
                status="ready",
                embedding=embedding_vector(query_vec),
            )
            s.add(ref)
            s.flush()

            # Add a face so the scan loop body is entered
            _add_face(s, v.id, fr.id, 0, emb=query_vec, quality_flags=0)

            search = ReferenceSearch(
                person_id=person.id,
                reference_ids=json.dumps([ref.id]),
                status="pending",
            )
            s.add(search)
            s.flush()
            sid = search.id
            s.commit()

        # Patch best_scores to blow up after status=running is written
        def _boom(*args, **kwargs):
            raise RuntimeError("simulated crash mid-scan")

        monkeypatch.setattr(mod, "best_scores", _boom)

        # The handler re-raises; we catch it here just to inspect the DB row
        with pytest.raises(RuntimeError, match="simulated crash"):
            match_reference({"search_id": sid}, _ctx(eng))

        with Session(bind=eng) as s2:
            row = s2.get(ReferenceSearch, sid)
            assert row.status == "failed"
            assert row.failure_reason == "error"
