"""MATCH_REFERENCE: score the whole library against a search's photos. Per-video
matches are library-wide (read-only display); per-cluster suggestions are
un-named clusters only (poisoning guard). Progress is COMMITTED as we page."""
from __future__ import annotations

import json
import time

import numpy as np
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import embedding_array
from framewise.contracts.enums import JobType
from framewise.config import get_settings
from framewise.db.models import Face, PersonReference, ReferenceSearch, Video
from framewise.faces.cluster_config import REF_FLOOR
from framewise.faces.reference_candidates import load_candidates
from framewise.faces.reference_match import rank_clusters_for_references
from framewise.faces.reference_search import best_scores, fold_video_scores, rank_video_matches
from framewise.faces.vector_search import shortlist_face_ids
from framewise.jobs import queue as q
from framewise.jobs.registry import register

_CHUNK = 2000
_VIDEO_TOP_K = 200
_CLUSTER_TOP_K = 100
_SCAN_FILTER = (Face.embedding.is_not(None), Face.quality_flags == 0, Face.ignored == False)  # noqa: E712
# Heartbeat cadence (seconds of monotonic time) for renewing the job lease during
# the chunked library scan so reclaim_orphans doesn't requeue a long scan mid-run.
# Mirrors _scan_body's ~60s beat; a module constant so tests can force the cadence.
_LEASE_HEARTBEAT_SECS = 60


@register(JobType.MATCH_REFERENCE)
def match_reference(payload: dict, ctx: dict) -> None:
    engine = ctx["conn"].engine
    sid = payload["search_id"]

    def write(**vals):
        with Session(bind=engine) as s:
            s.execute(update(ReferenceSearch).where(ReferenceSearch.id == sid).values(**vals))
            s.commit()

    with Session(bind=engine) as s:
        search = s.get(ReferenceSearch, sid)
        if search is None:
            return
        ref_ids = json.loads(search.reference_ids)
        person_id = search.person_id

    try:
        write(status="running")
        query_vecs, usable = _load_query_vecs(engine, ref_ids)
        if query_vecs.size == 0:
            write(status="failed", failure_reason="no_query")
            return

        with Session(bind=engine) as s:
            face_ids, candidate_truncated = shortlist_face_ids(
                s,
                query_vecs,
                candidate_limit=get_settings().reference_candidate_limit,
                cosine_floor=REF_FLOOR,
            )
        write(total=len(face_ids), scanned=0)

        # Lease heartbeat (issue #17): a library-wide face scan can outlast
        # FRAMEWISE_JOB_LEASE_SECONDS; without renewal the periodic reclaim_orphans
        # requeues this job while it's still running and a second worker re-runs it
        # concurrently. renew_lease self-commits on a fresh connection, so it never
        # disturbs the per-chunk read sessions. None-guard mirrors _scan_body (tests
        # invoke the handler with a minimal ctx that has no job_id).
        conn = ctx.get("conn")
        job_id = ctx.get("job_id")
        last_beat = time.monotonic()

        folded: dict[int, tuple[float, int]] = {}
        scanned = 0
        for start in range(0, len(face_ids), _CHUNK):
            chunk_ids = face_ids[start:start + _CHUNK]
            with Session(bind=engine) as s:
                rows = s.execute(
                    select(Face.id, Face.video_id, Face.embedding)
                    .where(*_SCAN_FILTER, Face.id.in_(chunk_ids))
                ).all()
            vecs = np.stack([embedding_array(r[2]) for r in rows]).astype(np.float32)
            vids = np.array([int(r[1]) for r in rows], dtype=np.int64)
            part = fold_video_scores(vids, best_scores(query_vecs, vecs))
            for vid, (sc, cnt) in part.items():
                prev = folded.get(vid)
                folded[vid] = (max(prev[0], sc), prev[1] + cnt) if prev else (sc, cnt)
            scanned += len(rows)
            write(scanned=scanned)
            if conn is not None and time.monotonic() - last_beat > _LEASE_HEARTBEAT_SECS:
                q.renew_lease(conn, job_id)
                last_beat = time.monotonic()

        video_matches = rank_video_matches(folded, REF_FLOOR, _VIDEO_TOP_K)
        with Session(bind=engine) as s:
            videos_json = _decorate_videos(s, video_matches)
            candidates = load_candidates(s, exclude_person_id=person_id)
        cluster_matches = rank_clusters_for_references(query_vecs, candidates, _CLUSTER_TOP_K)
        clusters_json = [
            {"cluster_id": m.cluster_id, "version": m.version, "score": m.score, "tier": m.tier,
             "size": m.size, "hero_sha": m.hero_sha, "sample_crops": m.sample_crops,
             "video_count": m.video_count} for m in cluster_matches
        ]
        counts = {
            "videos": len(videos_json),
            "strong": sum(v["tier"] == "strong" for v in videos_json),
            "likely": sum(v["tier"] == "likely" for v in videos_json),
            "possible": sum(v["tier"] == "possible" for v in videos_json),
            "videos_truncated": candidate_truncated or
                                len(rank_video_matches(folded, REF_FLOOR, 10**9)) > _VIDEO_TOP_K,
            "clusters_truncated": len(candidates) > _CLUSTER_TOP_K and len(clusters_json) == _CLUSTER_TOP_K,
        }
        result = {"videos": videos_json, "clusters": clusters_json, "counts": counts,
                  "references": {"usable": usable, "total": len(ref_ids)}}
        write(status="ready", scanned=scanned, result=json.dumps(result), failure_reason=None)
    except Exception:
        write(status="failed", failure_reason="error")
        raise


def _load_query_vecs(engine, ref_ids: list[int]) -> tuple[np.ndarray, int]:
    vecs = []
    with Session(bind=engine) as s:
        for r in s.scalars(select(PersonReference).where(PersonReference.id.in_(ref_ids))):
            if r.status == "ready" and r.embedding is not None:
                vecs.append(embedding_array(r.embedding))
    if not vecs:
        return np.zeros((0, 512), np.float32), 0
    return np.stack(vecs).astype(np.float32), len(vecs)


def _decorate_videos(s: Session, matches: list) -> list[dict]:
    if not matches:
        return []
    meta = {r[0]: r for r in s.execute(
        select(Video.id, Video.filename, Video.thumbnail_sha, Video.duration)
        .where(Video.id.in_([m.video_id for m in matches])))}
    out = []
    for m in matches:
        r = meta.get(m.video_id)
        out.append({"video_id": m.video_id, "filename": r[1] if r else "",
                    "thumbnail_sha": r[2] if r else None, "duration": r[3] if r else None,
                    "score": m.score, "tier": m.tier, "face_count": m.face_count})
    return out
