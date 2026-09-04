import base64
import json
from typing import Literal

from fastapi import APIRouter, Body, Query
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, tuple_
from sqlalchemy.exc import DataError

from framewise.api.deps import get_engine
from framewise.contracts.envelope import error, ok, encode_cursor, safe_decode_cursor
from framewise.contracts.enums import ClusterStatus
from framewise.db.models import FaceCluster, Face, Person, Video
from framewise.db.session import make_session_factory
from framewise.faces import review as rv
from framewise.faces.identity import confirmed_person_ids_subq
from framewise.faces.review import review_error_response

router = APIRouter()
PAGE = 50
ReviewSort = Literal["largest", "match"]

_422 = {422: {"description": "Request validation error"}}
_400_404_409 = {
    400: {"description": "Business validation error"},
    404: {"description": "Cluster or person not found"},
    409: {"description": "Stale cluster version (cluster_superseded)"},
}
_400_404_409_422 = {**_400_404_409, **_422}


def _encode_face_debug_cursor(score: float, face_id: int) -> str:
    payload = json.dumps([score, face_id], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(payload).decode()


def _decode_face_debug_cursor(cursor: str | None) -> tuple[float, int] | None:
    if cursor is None:
        return None
    try:
        value = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
        if (
            not isinstance(value, list)
            or len(value) != 2
            or isinstance(value[0], bool)
            or not isinstance(value[0], (int, float))
            or isinstance(value[1], bool)
            or not isinstance(value[1], int)
            or value[1] < 0
        ):
            return None
        return float(value[0]), value[1]
    except Exception:
        return None


@router.get(
    "/faces/debug",
    responses={
        200: {"description": "Face crops in ascending detection-confidence order"},
        400: {"description": "Invalid confidence range"},
        **_422,
    },
)
def face_debug(
    min_confidence: float = Query(0.0, ge=0.0, le=1.0),
    max_confidence: float = Query(1.0, ge=0.0, le=1.0),
    min_exclusive: bool = False,
    max_exclusive: bool = False,
    cursor: str | None = None,
):
    if min_confidence > max_confidence:
        return JSONResponse(
            error(
                "invalid_range",
                "minimum confidence cannot exceed maximum confidence",
            ),
            status_code=400,
        )

    lower = (
        Face.det_score > min_confidence
        if min_exclusive
        else Face.det_score >= min_confidence
    )
    upper = (
        Face.det_score < max_confidence
        if max_exclusive
        else Face.det_score <= max_confidence
    )
    query = (
        select(Face.id, Face.crop_sha, Face.det_score)
        .join(Video, Video.id == Face.video_id)
        .where(Video.deleted.is_(False), lower, upper)
        .order_by(Face.det_score, Face.id)
    )
    if after := _decode_face_debug_cursor(cursor):
        query = query.where(tuple_(Face.det_score, Face.id) > tuple_(after[0], after[1]))

    with make_session_factory(get_engine())() as session:
        rows = session.execute(query.limit(PAGE + 1)).all()

    page = rows[:PAGE]
    items = [
        {"id": row.id, "crop_sha": row.crop_sha, "det_score": row.det_score}
        for row in page
    ]
    next_cursor = (
        _encode_face_debug_cursor(page[-1].det_score, page[-1].id)
        if len(rows) > PAGE
        else None
    )
    return ok({"items": items, "next_cursor": next_cursor})


def _sample_crops_batch(s, clusters, limit: int = 4) -> dict[int, list[str]]:
    """Batched preview crops for a whole page of clusters, keyed by cluster id.

    Per cluster the selection is identical to the old per-cluster path: up to
    `limit` crop_shas, medoids first (only faces still belonging to that cluster,
    de-duplicated, in medoid order), then filled from the best-scoring faces
    (det_score desc, id) — preserving the "fewer than `limit` when a top fill
    face overlaps a medoid" edge. Only the query fan-out changes: the medoid
    faces are fetched in ONE `id IN (...)` query and the fill candidates in ONE
    window query (top `limit` per cluster) instead of one query per cluster."""
    ids = [c.id for c in clusters]
    if not ids:
        return {}

    # --- medoids: gather every referenced medoid id across the page, fetch once ---
    medoid_ids: dict[int, list[int]] = {}
    all_medoid_ids: set[int] = set()
    for c in clusters:
        if not c.medoid_face_ids:
            continue
        try:
            medoids = json.loads(c.medoid_face_ids)
        except (ValueError, TypeError):
            medoids = []
        med = medoids[:limit]
        medoid_ids[c.id] = med
        all_medoid_ids.update(med)
    # id -> (cluster_id, crop_sha); fetched cluster-agnostically so a stale medoid
    # reassigned to another cluster is still resolvable (and then excluded below).
    medoid_faces: dict[int, tuple[int | None, str]] = {}
    if all_medoid_ids:
        medoid_faces = {row.id: (row.cluster_id, row.crop_sha) for row in s.execute(
            select(Face.id, Face.cluster_id, Face.crop_sha)
            .where(Face.id.in_(all_medoid_ids)))}

    # --- fill: top `limit` faces per cluster by (det_score desc, id) in ONE query ---
    rn = func.row_number().over(
        partition_by=Face.cluster_id,
        order_by=(Face.det_score.desc(), Face.id)).label("rn")
    ranked = (select(Face.id, Face.cluster_id, Face.crop_sha, rn)
              .where(Face.cluster_id.in_(ids)).subquery())
    fill: dict[int, list[tuple[int, str]]] = {cid: [] for cid in ids}
    for row in s.execute(
            select(ranked.c.id, ranked.c.cluster_id, ranked.c.crop_sha)
            .where(ranked.c.rn <= limit)
            .order_by(ranked.c.cluster_id, ranked.c.rn)):
        fill[row.cluster_id].append((row.id, row.crop_sha))

    result: dict[int, list[str]] = {}
    for c in clusters:
        shas: list[str] = []
        seen: set[int] = set()
        for fid in medoid_ids.get(c.id, []):
            face = medoid_faces.get(fid)
            # only this cluster's faces — a stale medoid reassigned elsewhere must not leak in
            if face is not None and face[0] == c.id and fid not in seen:
                shas.append(face[1]); seen.add(fid)
        if len(shas) < limit:
            # the old fill queried exactly `limit - len(shas)` candidates; slice the
            # pre-ranked top-`limit` list to the same prefix, then apply the seen filter.
            for fid, sha in fill.get(c.id, [])[:limit - len(shas)]:
                if fid not in seen:
                    shas.append(sha); seen.add(fid)
                if len(shas) >= limit:
                    break
        result[c.id] = shas[:limit]
    return result


def _top_match_score(sugg: dict, person_id: int, cid: int) -> float | None:
    """Score of cluster `cid`'s #1 suggestion when it is `person_id` at
    strong/likely confidence, else None. (Used to filter the review queue to
    one likely person.)"""
    top = (sugg.get(cid) or [None])[0]
    if top and top["person_id"] == person_id \
            and top["confidence"] in ("strong", "likely"):
        return top["score"]
    return None


@router.get("/clusters/review",
            responses={200: {"description": "Paginated list of unreviewed clusters"},
                       **_422})
def review_list(cursor: str | None = None, suggested_person: int | None = None,
                sort: ReviewSort = "largest", include_suggestions: bool = True):
    off = safe_decode_cursor(cursor)
    with make_session_factory(get_engine())() as s:
        # Summary refreshes intentionally avoid importing/scoring the ML-heavy
        # suggestion path. Match/person queues always require it.
        cluster_suggestions = None
        if include_suggestions or sort == "match" or suggested_person is not None:
            from framewise.faces.suggest import cluster_suggestions
        video_counts: dict[int, int] | None = None
        if suggested_person is None:
            if sort == "largest":
                # "Largest" orders by the number the tiles actually display — the
                # LIVE distinct-video count — not FaceCluster.size, which is a raw
                # detection count frozen at creation (never decremented on eject).
                live_videos = (
                    select(
                        Face.cluster_id.label("cluster_id"),
                        func.count(func.distinct(Face.video_id)).label("video_count"),
                    )
                    .join(FaceCluster, FaceCluster.id == Face.cluster_id)
                    .where(FaceCluster.status == ClusterStatus.UNREVIEWED.value)
                    .group_by(Face.cluster_id)
                    .subquery()
                )
                rows = s.scalars(
                    select(FaceCluster)
                    .outerjoin(live_videos, live_videos.c.cluster_id == FaceCluster.id)
                    .where(FaceCluster.status == ClusterStatus.UNREVIEWED.value)
                    .order_by(func.coalesce(live_videos.c.video_count, 0).desc(),
                              FaceCluster.size.desc(), FaceCluster.id)
                    .offset(off).limit(PAGE + 1)).all()
                page = rows[:PAGE]
                sugg = (cluster_suggestions(s, [c.id for c in page])
                        if include_suggestions else {})
                has_more = len(rows) > PAGE
                total = s.scalar(
                    select(func.count()).select_from(FaceCluster)
                    .where(FaceCluster.status == ClusterStatus.UNREVIEWED.value)) or 0
            else:
                all_clusters = s.scalars(
                    select(FaceCluster).where(FaceCluster.status == ClusterStatus.UNREVIEWED.value)
                    .order_by(FaceCluster.id)).all()
                sugg = cluster_suggestions(s, [c.id for c in all_clusters])
                cluster_ids = [c.id for c in all_clusters]
                video_counts = dict(s.execute(
                    select(Face.cluster_id, func.count(func.distinct(Face.video_id)))
                    .where(Face.cluster_id.in_(cluster_ids))
                    .group_by(Face.cluster_id)).all()) if cluster_ids else {}

                def match_key(cluster: FaceCluster) -> tuple[float, int, int, int]:
                    top = (sugg.get(cluster.id) or [None])[0]
                    score = float(top["score"]) if top else -1.0
                    return (-score, -video_counts.get(cluster.id, 0), -cluster.size, cluster.id)

                all_clusters.sort(key=match_key)
                total = len(all_clusters)
                page = all_clusters[off:off + PAGE]
                has_more = off + PAGE < total
        else:
            # The candidate test (top match is this person at strong/likely) is on
            # a COMPUTED suggestion, not a column, so it can't be expressed in SQL.
            # Score every unreviewed cluster, keep the matches, order by score
            # desc, then page in memory.
            all_clusters = s.scalars(
                select(FaceCluster).where(FaceCluster.status == ClusterStatus.UNREVIEWED.value)
                .order_by(FaceCluster.id)).all()
            sugg = cluster_suggestions(s, [c.id for c in all_clusters])

            scored = [(c, sc) for c in all_clusters
                      if (sc := _top_match_score(sugg, suggested_person, c.id)) is not None]
            scored.sort(key=lambda t: (-t[1], t[0].id))   # score desc, id asc
            total = len(scored)
            page = [c for c, _ in scored[off:off + PAGE]]
            has_more = off + PAGE < total
        # Batch the per-cluster fan-out (was N+1: a distinct-video COUNT plus a
        # sample-crop lookup per cluster). One grouped COUNT for the whole page,
        # keyed by cluster; clusters with no faces are absent -> default 0.
        page_ids = [c.id for c in page]
        if video_counts is None:
            video_counts = dict(s.execute(
                select(Face.cluster_id, func.count(func.distinct(Face.video_id)))
                .where(Face.cluster_id.in_(page_ids))
                .group_by(Face.cluster_id)).all()) if page_ids else {}
        face_counts = dict(s.execute(
            select(Face.cluster_id, func.count(Face.id))
            .where(Face.cluster_id.in_(page_ids))
            .group_by(Face.cluster_id)).all()) if page_ids else {}
        crops = _sample_crops_batch(s, page)
        items = []
        for c in page:
            items.append({"cluster_id": c.id, "version": c.version, "size": c.size,
                          "status": c.status, "hero_sha": c.hero_sha,
                          "faces": face_counts.get(c.id, 0),
                          "videos": video_counts.get(c.id, 0),
                          "sample_crops": crops.get(c.id, []),
                          "suggestions": sugg.get(c.id, [])})
        nxt = encode_cursor(off + PAGE) if has_more else None
    return ok({"items": items, "next_cursor": nxt, "total": total})


@router.get("/clusters/{cid}/hero",
            responses={200: {"description": "Hero face for the cluster (lazy-computed)"},
                       404: {"description": "Cluster not found"}, **_422})
def cluster_hero(cid: int):
    from framewise.faces.hero import pick_hero
    try:
        with make_session_factory(get_engine())() as s:
            c = s.get(FaceCluster, cid)
            if c is None:
                return JSONResponse(error("not_found", "cluster not found"), status_code=404)
            if c.hero_sha and c.hero_face_id:
                f = s.get(Face, c.hero_face_id)
                if f is not None and f.cluster_id == c.id:
                    return ok({"face_id": c.hero_face_id, "hero_sha": c.hero_sha})
            res = pick_hero(s, c)            # lazy fallback (pre-feature clusters,
            if res is None:                  # ejected hero) — sanctioned rare API write
                return ok({"face_id": None, "hero_sha": None})
            c.hero_face_id, c.hero_sha = res
            s.commit()
            return ok({"face_id": c.hero_face_id, "hero_sha": c.hero_sha})
    except (OverflowError, ValueError, DataError):
        return JSONResponse(error("not_found", "cluster not found"), status_code=404)


def _run(fn, *a, **k):
    with make_session_factory(get_engine())() as s:
        try:
            res = fn(s, *a, **k); s.commit(); return ok(res)
        except rv.ReviewError as exc:
            return review_error_response(exc)
        except (OverflowError, ValueError, DataError):
            # Huge ints (schemathesis) that can't fit in legacy database INTEGER → not-found
            return JSONResponse(error("not_found", "resource not found"), status_code=404)


@router.post("/clusters/{cid}/name",
             responses={200: {"description": "Named successfully"},
                        **_400_404_409_422})
def name(cid: int, version: int = Body(...), name: str | None = Body(None),
         person_id: int | None = Body(None), face_ids: list[int] | None = Body(None)):
    # Guard against huge ints that can't map to a DB row (schemathesis generates them)
    try:
        return _run(rv.name_cluster, cid, version, name=name, person_id=person_id,
                    face_ids=face_ids)
    except (OverflowError, ValueError, DataError):
        return JSONResponse(error("not_found", "cluster not found"), status_code=404)


@router.post("/clusters/merge",
             responses={200: {"description": "Merged successfully"},
                        **_400_404_409_422})
def merge(cluster_ids: list[int] = Body(...), versions: list[int] = Body(...),
          target_name: str | None = Body(None), target_person_id: int | None = Body(None)):
    return _run(rv.merge_clusters, cluster_ids, versions,
                target_name=target_name, target_person_id=target_person_id)


@router.post("/clusters/{cid}/eject",
             responses={200: {"description": "Faces ejected"},
                        **_400_404_409_422})
def eject(cid: int, version: int = Body(...), face_ids: list[int] = Body(...)):
    try:
        return _run(rv.eject_faces, cid, version, face_ids)
    except (OverflowError, ValueError, DataError):
        return JSONResponse(error("not_found", "cluster not found"), status_code=404)


@router.post("/clusters/{cid}/not-a-person",
             responses={200: {"description": "Cluster marked as not-a-person"},
                        **_400_404_409_422})
def not_a_person(cid: int, version: int = Body(..., embed=True)):
    try:
        return _run(rv.mark_not_a_person, cid, version)
    except (OverflowError, ValueError, DataError):
        return JSONResponse(error("not_found", "cluster not found"), status_code=404)


@router.post("/clusters/bulk-assign",
             responses={200: {"description": "Bulk assign successful"},
                        **_400_404_409_422})
def bulk_assign(cluster_ids: list[int] = Body(...), versions: list[int] = Body(...),
                person_id: int = Body(...)):
    return _run(rv.bulk_assign, cluster_ids, versions, person_id)


@router.post("/actions/undo",
             responses={200: {"description": "Undo successful"},
                        400: {"description": "Unknown or already-undone token"},
                        404: {"description": "Malformed token not found"},
                        **_422})
def undo(undo_token: str = Body(..., embed=True)):
    return _run(rv.undo, undo_token)


@router.get("/clusters/{cid}/videos",
            responses={200: {"description": "Distinct videos the cluster's faces appear in"},
                       **_422})
def cluster_videos(cid: int):
    # Deferred import keeps this module ml-free on boot, matching the rest of the
    # router; _card lives in videos.py (importable without ML deps).
    from framewise.api.routers.videos import _card
    with make_session_factory(get_engine())() as s:
        try:
            # Distinct videos this cluster's faces appear in, most-seen-in first.
            cnt = func.count(Face.id).label("c")
            rows = s.execute(
                select(Face.video_id, cnt).where(Face.cluster_id == cid)
                .group_by(Face.video_id).order_by(cnt.desc(), Face.video_id)).all()
            order = [vid for vid, _ in rows]
            by_id = {v.id: v for v in s.scalars(
                select(Video).where(Video.id.in_(order)))} if order else {}
        except (OverflowError, ValueError, DataError):
            order, by_id = [], {}
        videos = [_card(by_id[vid]) for vid in order if vid in by_id]
    return ok({"videos": videos})


@router.get("/clusters/{cid}/faces",
            responses={200: {"description": "Faces in a cluster, best detection first"},
                       **_422})
def cluster_faces(cid: int, cursor: str | None = None):
    off = safe_decode_cursor(cursor)
    with make_session_factory(get_engine())() as s:
        try:
            rows = s.scalars(
                select(Face).where(Face.cluster_id == cid)
                .order_by(Face.det_score.desc(), Face.id).offset(off).limit(PAGE + 1)
            ).all()
        except (OverflowError, ValueError, DataError):
            rows = []
        faces = [{"id": f.id, "crop_sha": f.crop_sha, "det_score": f.det_score}
                 for f in rows[:PAGE]]
        nxt = encode_cursor(off + PAGE) if len(rows) > PAGE else None
    return ok({"faces": faces, "next_cursor": nxt})


@router.get("/videos/{video_id}/people",
            responses={200: {"description": "All face groups (named + unnamed) in the video"},
                       **_422})
def video_people(video_id: int):
    """Every distinct face group with non-ignored faces in the video: confirmed
    people (grouped by person) and not-yet-named groups (grouped by cluster).
    Each carries a cover crop from THIS video, the face count, and (for unnamed
    groups) the cluster version used to name it."""
    with make_session_factory(get_engine())() as s:
        try:
            rows = s.execute(
                select(Face.person_id, Face.cluster_id, Face.crop_sha)
                .where(Face.video_id == video_id, Face.ignored == False)  # noqa: E712
                .order_by(Face.det_score.desc(), Face.id)).all()         # best face first => cover
        except (OverflowError, ValueError, DataError):
            rows = []
        person_ids = {r.person_id for r in rows if r.person_id is not None}
        confirmed = set(s.scalars(
            select(Person.id).where(Person.id.in_(person_ids),
                                    Person.id.in_(confirmed_person_ids_subq())))) if person_ids else set()
        names = dict(s.execute(select(Person.id, Person.name)
                               .where(Person.id.in_(confirmed))).all()) if confirmed else {}

        groups: dict[tuple[str, int], dict] = {}
        for r in rows:
            if r.person_id in confirmed:
                key = ("person", r.person_id)
            elif r.cluster_id is not None:
                key = ("group", r.cluster_id)
            else:
                continue  # unclustered, unconfirmed stray face — no tile of its own
            g = groups.get(key)
            if g is None:
                groups[key] = {
                    "kind": key[0],
                    "person_id": r.person_id if key[0] == "person" else None,
                    "cluster_id": key[1] if key[0] == "group" else None,
                    "name": names.get(r.person_id) if key[0] == "person" else None,
                    "cover_crop_sha": r.crop_sha,   # first seen = best det_score
                    "face_count": 1, "version": None,
                }
            else:
                g["face_count"] += 1

        cl_ids = [g["cluster_id"] for g in groups.values() if g["cluster_id"] is not None]
        if cl_ids:
            vers = dict(s.execute(select(FaceCluster.id, FaceCluster.version)
                                  .where(FaceCluster.id.in_(cl_ids))).all())
            for g in groups.values():
                if g["cluster_id"] is not None:
                    g["version"] = vers.get(g["cluster_id"])

        items = sorted(groups.values(),
                       key=lambda g: (-g["face_count"], g["person_id"] or 0, g["cluster_id"] or 0))
    return ok({"items": items})


@router.get("/videos/{video_id}/group-faces",
            responses={200: {"description": "A group's faces within this video"},
                       400: {"description": "person_id or cluster_id required"}, **_422})
def video_group_faces(video_id: int, person_id: int | None = None, cluster_id: int | None = None):
    """The faces of one group (by person or cluster) within a single video, best
    detection first — backs the review/tag modal."""
    if person_id is None and cluster_id is None:
        return JSONResponse(error("bad_request", "person_id or cluster_id required"), status_code=400)
    with make_session_factory(get_engine())() as s:
        q = (select(Face).where(Face.video_id == video_id, Face.ignored == False)  # noqa: E712
             .order_by(Face.det_score.desc(), Face.id))
        q = q.where(Face.person_id == person_id) if person_id is not None \
            else q.where(Face.cluster_id == cluster_id)
        try:
            faces = [{"id": f.id, "crop_sha": f.crop_sha, "det_score": f.det_score}
                     for f in s.scalars(q)]
        except (OverflowError, ValueError, DataError):
            faces = []
    return ok({"faces": faces})


@router.post("/videos/{video_id}/untag",
             responses={200: {"description": "Person/group untagged from this video"},
                        **_400_404_409_422})
def untag_video(video_id: int, person_id: int | None = Body(None),
                cluster_id: int | None = Body(None)):
    return _run(rv.untag_video_faces, video_id, person_id=person_id, cluster_id=cluster_id)
