import json

from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from framewise.api.deps import get_engine
from framewise.contracts.envelope import error, ok, encode_cursor, decode_cursor
from framewise.db.models import FaceCluster, Face, Person, Video
from framewise.db.session import make_session_factory
from framewise.faces import review as rv
from framewise.faces.identity import confirmed_person_ids_subq

router = APIRouter()
PAGE = 50

_422 = {422: {"description": "Request validation error"}}
_400_404_409 = {
    400: {"description": "Business validation error"},
    404: {"description": "Cluster or person not found"},
    409: {"description": "Stale cluster version (cluster_superseded)"},
}
_400_404_409_422 = {**_400_404_409, **_422}


def _err(exc: rv.ReviewError):
    msg = str(exc)
    if "cluster_superseded" in msg:
        return JSONResponse(error("cluster_superseded", msg), status_code=409)
    if "not found" in msg:
        return JSONResponse(error("not_found", msg), status_code=404)
    return JSONResponse(error("review_error", msg), status_code=400)


def _safe_decode_cursor(cursor: str | None) -> int:
    """Decode a pagination cursor, returning 0 on any invalid input."""
    if cursor is None:
        return 0
    try:
        result = decode_cursor(cursor)
        return result if result is not None else 0
    except Exception:
        return 0


def _sample_crops(s, cluster, limit: int = 4) -> list[str]:
    """Up to `limit` crop_shas to preview a cluster: medoids first (if any),
    then fill from the best-scoring faces."""
    shas: list[str] = []
    seen: set[int] = set()
    if cluster.medoid_face_ids:
        try:
            medoids = json.loads(cluster.medoid_face_ids)
        except (ValueError, TypeError):
            medoids = []
        for fid in medoids[:limit]:
            f = s.get(Face, fid)
            # only this cluster's faces — a stale medoid reassigned elsewhere must not leak in
            if f is not None and f.cluster_id == cluster.id and f.id not in seen:
                shas.append(f.crop_sha); seen.add(f.id)
    if len(shas) < limit:
        for f in s.scalars(select(Face).where(Face.cluster_id == cluster.id)
                           .order_by(Face.det_score.desc(), Face.id).limit(limit - len(shas))):
            if f.id not in seen:
                shas.append(f.crop_sha); seen.add(f.id)
            if len(shas) >= limit:
                break
    return shas[:limit]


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
def review_list(cursor: str | None = None, suggested_person: int | None = None):
    off = _safe_decode_cursor(cursor)
    with make_session_factory(get_engine())() as s:
        # Deferred import: cluster_suggestions pulls faces.core -> sklearn, which
        # the base/Docker image lacks. Importing at call time keeps the API
        # booting ml-free (phase0 docker-smoke/egress invariant).
        from framewise.faces.suggest import cluster_suggestions
        if suggested_person is None:
            # "Largest" orders by the number the tiles actually display — the
            # LIVE distinct-video count — not FaceCluster.size, which is a raw
            # detection count frozen at creation (never decremented on eject).
            live_videos = (
                select(func.count(func.distinct(Face.video_id)))
                .where(Face.cluster_id == FaceCluster.id)
                .correlate(FaceCluster).scalar_subquery())
            rows = s.scalars(
                select(FaceCluster).where(FaceCluster.status == "unreviewed")
                .order_by(live_videos.desc(), FaceCluster.size.desc(), FaceCluster.id)
                .offset(off).limit(PAGE + 1)).all()
            page = rows[:PAGE]
            sugg = cluster_suggestions(s, [c.id for c in page])
            has_more = len(rows) > PAGE
            total = s.scalar(
                select(func.count()).select_from(FaceCluster)
                .where(FaceCluster.status == "unreviewed")) or 0
        else:
            # The candidate test (top match is this person at strong/likely) is on
            # a COMPUTED suggestion, not a column, so it can't be expressed in SQL.
            # Score every unreviewed cluster, keep the matches, order by score
            # desc, then page in memory.
            all_clusters = s.scalars(
                select(FaceCluster).where(FaceCluster.status == "unreviewed")
                .order_by(FaceCluster.id)).all()
            sugg = cluster_suggestions(s, [c.id for c in all_clusters])

            scored = [(c, sc) for c in all_clusters
                      if (sc := _top_match_score(sugg, suggested_person, c.id)) is not None]
            scored.sort(key=lambda t: (-t[1], t[0].id))   # score desc, id asc
            total = len(scored)
            page = [c for c, _ in scored[off:off + PAGE]]
            has_more = off + PAGE < total
        items = []
        for c in page:
            vids = s.scalar(select(func.count(func.distinct(Face.video_id)))
                            .where(Face.cluster_id == c.id)) or 0
            items.append({"cluster_id": c.id, "version": c.version, "size": c.size,
                          "status": c.status, "hero_sha": c.hero_sha, "videos": vids,
                          "sample_crops": _sample_crops(s, c),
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
    except (OverflowError, ValueError):
        return JSONResponse(error("not_found", "cluster not found"), status_code=404)


def _run(fn, *a, **k):
    with make_session_factory(get_engine())() as s:
        try:
            res = fn(s, *a, **k); s.commit(); return ok(res)
        except rv.ReviewError as exc:
            return _err(exc)
        except (OverflowError, ValueError):
            # Huge ints (schemathesis) that can't fit in SQLite INTEGER → not-found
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
    except (OverflowError, ValueError):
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
    except (OverflowError, ValueError):
        return JSONResponse(error("not_found", "cluster not found"), status_code=404)


@router.post("/clusters/{cid}/not-a-person",
             responses={200: {"description": "Cluster marked as not-a-person"},
                        **_400_404_409_422})
def not_a_person(cid: int, version: int = Body(..., embed=True)):
    try:
        return _run(rv.mark_not_a_person, cid, version)
    except (OverflowError, ValueError):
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
        except (OverflowError, ValueError):
            order, by_id = [], {}
        videos = [_card(by_id[vid]) for vid in order if vid in by_id]
    return ok({"videos": videos})


@router.get("/clusters/{cid}/faces",
            responses={200: {"description": "Faces in a cluster, best detection first"},
                       **_422})
def cluster_faces(cid: int, cursor: str | None = None):
    off = _safe_decode_cursor(cursor)
    with make_session_factory(get_engine())() as s:
        try:
            rows = s.scalars(
                select(Face).where(Face.cluster_id == cid)
                .order_by(Face.det_score.desc(), Face.id).offset(off).limit(PAGE + 1)
            ).all()
        except (OverflowError, ValueError):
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
        except (OverflowError, ValueError):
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
        except (OverflowError, ValueError):
            faces = []
    return ok({"faces": faces})


@router.post("/videos/{video_id}/untag",
             responses={200: {"description": "Person/group untagged from this video"},
                        **_400_404_409_422})
def untag_video(video_id: int, person_id: int | None = Body(None),
                cluster_id: int | None = Body(None)):
    return _run(rv.untag_video_faces, video_id, person_id=person_id, cluster_id=cluster_id)
