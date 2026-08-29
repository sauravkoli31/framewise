import json

from fastapi import APIRouter, Body, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.exc import DataError

from framewise.api.deps import get_engine
from framewise.config import get_settings
from framewise.contracts.envelope import error, ok
from framewise.contracts.enums import JobType
from framewise.db.models import Person, Face, PersonReference, ReferenceSearch
from framewise.db.session import make_session_factory
from framewise.faces.identity import confirmed_person_ids_subq
from framewise.faces.review import review_error_response
from framewise.jobs.queue import enqueue

MAX_SEARCH_REFERENCES = 20
MATCH_REFERENCE_PRIORITY = 150
_DATABASE_ID_MAX = 2**31 - 1

router = APIRouter()


@router.get("/people",
            responses={200: {"description": "Confirmed people with non-ignored faces, by face count"}})
def list_people():
    # Only USER-CONFIRMED people (named/merged, or created from a reference photo)
    # are listed — provisional persons auto-created by clustering are internal
    # plumbing and stay hidden. Face count still includes every non-ignored face
    # (locked + later auto-assigned ones).
    #
    # OUTER join (Person LEFT JOIN Face) so a reference-only confirmed person —
    # who has zero faces — still appears with face_count=0 / video_count=0 and
    # their reference cover. The join predicate carries the ignored==False filter
    # (it must NOT live in WHERE, or the outer join would degrade to an inner one
    # and drop the 0-face rows). func.count(Face.id) is 0 when no face matches.
    with make_session_factory(get_engine())() as s:
        rows = s.execute(
            select(Person.id, Person.name, Person.cover_face_id, Person.cover_crop_sha,
                   func.count(Face.id), func.count(func.distinct(Face.video_id)))
            .outerjoin(Face, (Face.person_id == Person.id) & (Face.ignored == False))  # noqa: E712
            .where(Person.id.in_(confirmed_person_ids_subq()))
            # Order by the number the card displays (distinct videos), face count
            # as a finer tiebreak, then Person.id.desc() so equal-count persons
            # (incl. all reference-only ones, video_count=0) order deterministically.
            .group_by(Person.id).order_by(func.count(func.distinct(Face.video_id)).desc(),
                                          func.count(Face.id).desc(), Person.id.desc())
        ).all()
        # Cover resolution: prefer the explicit Person.cover_crop_sha override
        # (e.g. a reference photo) and ONLY batch-look-up face crops for the rows
        # that lack one — keeps the lookup single-query (no N+1).
        fallback_ids = [cover for _, _, cover, override, _, _ in rows
                        if override is None and cover is not None]
        crops: dict[int, str] = {}
        if fallback_ids:
            crops = {fid: sha for fid, sha in s.execute(
                select(Face.id, Face.crop_sha).where(Face.id.in_(fallback_ids))).all()}
        # video_count = distinct videos the person appears in (shown on the card
        # instead of the raw face/image count); face_count kept for compatibility.
        items = [{"id": pid, "name": name, "cover_face_id": cover,
                  "cover_crop_sha": override if override is not None
                  else (crops.get(cover) if cover is not None else None),
                  "face_count": n, "video_count": vcount}
                 for pid, name, cover, override, n, vcount in rows]
    return ok({"items": items})


@router.post("/people/{person_id}/rename",
             responses={200: {"description": "Renamed"},
                        400: {"description": "Blank name"},
                        404: {"description": "Person not found"}})
def rename_person(person_id: int, name: str = Body(..., embed=True)):
    cleaned = name.strip()
    if not cleaned:
        return JSONResponse(error("blank_name", "name cannot be blank"), status_code=400)
    with make_session_factory(get_engine())() as s:
        try:
            p = s.get(Person, person_id)
        except (OverflowError, ValueError, DataError):
            p = None
        if p is None:
            return JSONResponse(error("not_found", "person not found"), status_code=404)
        p.name = cleaned
        s.commit()
        return ok({"id": p.id, "name": p.name})


@router.post("/people/references",
             responses={200: {"description": "Reference accepted; embed job enqueued"},
                        400: {"description": "Not multipart / missing 'file' field"},
                        413: {"description": "Upload exceeds the size cap"},
                        415: {"description": "Not a JPEG/PNG image"}})
async def upload_reference(request: Request):
    """Accept a multipart ``file`` reference image: stream-cap the body, sniff
    its magic bytes, persist a pending temp + ``PersonReference`` row, and
    enqueue an EMBED_REFERENCE job. Validation happens BEFORE any DB row is
    created, so a rejection never leaves an orphan row or temp file."""
    # ML imports are deferred: reference cores + upload helpers are ML-free.
    from framewise.faces import reference
    from framewise.faces.reference_reaper import reap_unattached_references
    from framewise.api.upload_limits import (UploadMalformed, UploadTooLarge,
                                             read_capped_upload)
    from framewise.media import reference_store
    from framewise.jobs.queue import enqueue
    from framewise.contracts.enums import JobType

    data_dir = get_settings().data_dir

    # Prune-on-write: drop stale unattached references before adding a new one.
    # Blocking DB work — offload to the threadpool so it doesn't stall the
    # event loop (mirrors progress.py's `_snapshot` / run_in_threadpool idiom).
    def _reap() -> None:
        with make_session_factory(get_engine())() as s:
            reap_unattached_references(s, data_dir=data_dir)
            s.commit()
    await run_in_threadpool(_reap)

    # Stream the body with a hard byte cap (read the constant at call time so the
    # cap is monkeypatchable in tests). Rejections happen before any row exists.
    try:
        up = await read_capped_upload(request, "file", reference.MAX_REFERENCE_BYTES)
    except UploadTooLarge:
        return JSONResponse(error("too_large", "reference image exceeds the size limit"),
                            status_code=413)
    except UploadMalformed:
        return JSONResponse(error("bad_request", "expected a multipart 'file' field"),
                            status_code=400)

    kind = reference.sniff_image_kind(up.content[:16])
    if kind is None:
        return JSONResponse(error("bad_type", "only JPEG or PNG images are accepted"),
                            status_code=415)

    raw = up.content

    # Blocking file write + DB write — offload to the threadpool as well.
    def _persist() -> int:
        with make_session_factory(get_engine())() as s:
            ref = PersonReference(status="pending")
            s.add(ref)
            s.flush()                     # assign id for the pending temp path
            reference_store.write_pending(data_dir, ref.id, raw)
            enqueue(s, JobType.EMBED_REFERENCE, {"reference_id": ref.id})
            ref_id = ref.id
            s.commit()
            return ref_id
    ref_id = await run_in_threadpool(_persist)
    return ok({"reference_id": ref_id, "status": "pending"})


@router.get("/people/references/{reference_id}",
            responses={200: {"description": "Reference status + (when ready) artifacts"},
                       404: {"description": "Reference not found"}})
def reference_status(reference_id: int):
    with make_session_factory(get_engine())() as s:
        try:
            ref = s.get(PersonReference, reference_id)
        except (OverflowError, ValueError, DataError):
            ref = None
        if ref is None:
            return JSONResponse(error("not_found", "reference not found"), status_code=404)
        return ok({
            "status": ref.status,
            "crop_sha": ref.crop_sha,
            "det_score": ref.det_score,
            "quality_flags": ref.quality_flags,
            "faces_detected": ref.faces_detected,
            "failure_reason": ref.failure_reason,
            "image_sha": ref.image_sha,
            "bbox": ref.bbox,
            "image_w": ref.image_w,
            "image_h": ref.image_h,
        })


class CreateSearchBody(BaseModel):
    reference_ids: list[int]
    person_id: int | None = None


@router.post("/people/searches",
             responses={200: {"description": "Search created or deduped"},
                        400: {"description": "Bad request (empty list, too many, unknown ref/person)"},
                        409: {"description": "A reference is not ready yet"}})
def create_search(body: CreateSearchBody):
    if not body.reference_ids:
        return JSONResponse(error("bad_request", "no reference_ids"), status_code=400)
    if len(body.reference_ids) > MAX_SEARCH_REFERENCES:
        return JSONResponse(
            error("bad_request", f"max {MAX_SEARCH_REFERENCES} photos"), status_code=400)
    with make_session_factory(get_engine())() as s:
        if body.person_id is not None:
            try:
                person = s.get(Person, body.person_id)
            except (OverflowError, ValueError, DataError):
                person = None   # an out-of-range identifier cannot exist
            if person is None:
                return JSONResponse(error("bad_request", "unknown person"), status_code=400)
        # PostgreSQL INTEGER identifiers are positive signed 32-bit values.
        bindable = [r for r in body.reference_ids if 0 < r <= _DATABASE_ID_MAX]
        found = {r.id: r for r in s.scalars(
            select(PersonReference).where(PersonReference.id.in_(bindable)))}
        for rid in body.reference_ids:
            if rid not in found:
                return JSONResponse(
                    error("bad_request", f"unknown reference {rid}"), status_code=400)
            if found[rid].status != "ready":
                return JSONResponse(
                    error("not_ready", f"reference {rid} not ready"), status_code=409)
        key = json.dumps(sorted(body.reference_ids))
        existing = s.scalars(
            select(ReferenceSearch).where(
                ReferenceSearch.status.in_(["pending", "running"]),
                ReferenceSearch.reference_ids == key,
            )).all()
        for e in existing:
            if e.person_id == body.person_id:
                return ok({"search_id": e.id, "status": e.status, "deduped": True})
        search = ReferenceSearch(reference_ids=key, person_id=body.person_id,
                                 status="pending", scanned=0, total=0)
        s.add(search)
        s.flush()
        enqueue(s, JobType.MATCH_REFERENCE, {"search_id": search.id},
                priority=MATCH_REFERENCE_PRIORITY)
        s.commit()
        return ok({"search_id": search.id, "status": "pending", "deduped": False})


@router.get("/people/searches/{search_id}",
            responses={200: {"description": "Search status + result"},
                       404: {"description": "Search not found"}})
def get_search(search_id: int):
    with make_session_factory(get_engine())() as s:
        try:
            search = s.get(ReferenceSearch, search_id)
        except (OverflowError, ValueError, DataError):
            search = None
        if search is None:
            return JSONResponse(error("not_found", "search not found"), status_code=404)
        percent = round(100 * search.scanned / search.total) if search.total else 0
        return ok({
            "status": search.status,
            "scanned": search.scanned,
            "total": search.total,
            "percent": percent,
            "person_id": search.person_id,
            "reference_ids": json.loads(search.reference_ids),
            "failure_reason": search.failure_reason,
            "result": json.loads(search.result) if search.result else None,
        })


# Server-side cap on the number of ranked matches a single request may return.
_MATCHES_TOP_K_CAP = 100


@router.get("/people/references/{reference_id}/matches",
            responses={200: {"description": "Ranked cluster matches (medoid-max, tiered)"},
                       404: {"description": "Reference not found"},
                       409: {"description": "Reference is not ready yet (not_ready)"}})
def reference_matches(reference_id: int, person_id: int | None = None,
                      top_k: int = 50):
    # Reference cores are ML-free; importing them keeps the API boot ml-free.
    from framewise.contracts.embeddings import embedding_array
    from framewise.faces.reference_candidates import load_candidates
    from framewise.faces.reference_match import rank_clusters_for_reference

    # Clamp top_k into [1, cap] server-side (defends against huge client values).
    top_k = max(1, min(top_k, _MATCHES_TOP_K_CAP))

    with make_session_factory(get_engine())() as s:
        try:
            ref = s.get(PersonReference, reference_id)
        except (OverflowError, ValueError, DataError):
            ref = None
        if ref is None:
            return JSONResponse(error("not_found", "reference not found"), status_code=404)
        if ref.status != "ready" or ref.embedding is None:
            return JSONResponse(error("not_ready", "reference is not ready"), status_code=409)

        try:
            candidates = load_candidates(s, exclude_person_id=person_id)
        except (OverflowError, ValueError, DataError):
            # A huge person_id that can't map to a row excludes nothing.
            candidates = load_candidates(s, exclude_person_id=None)

        ref_vec = embedding_array(ref.embedding)
        matches = rank_clusters_for_reference(ref_vec, candidates, top_k)
        items = [{
            "cluster_id": m.cluster_id,
            "version": m.version,
            "score": m.score,
            "tier": m.tier,
            "size": m.size,
            "hero_sha": m.hero_sha,
            "sample_crops": m.sample_crops,
            "video_count": m.video_count,
        } for m in matches]
    return ok({"items": items})


# GET /people/references and GET /people/searches: those collections are
# POST-only, but without an explicit GET route the `{person_id}` capture below
# fully matches the path (person_id="references"/"searches") and turns the
# RFC-required 405 into a 422 int-coercion error. Hidden from the schema —
# they document nothing; they only restore Starlette's 405 + Allow behaviour.
@router.get("/people/references", include_in_schema=False)
@router.get("/people/searches", include_in_schema=False)
def _post_only_collection():
    return JSONResponse(error("method_not_allowed", "method not allowed"),
                        status_code=405, headers={"Allow": "POST"})


# Defined AFTER the literal-prefix `/people/references/...` routes so the
# `{person_id}` capture can never shadow them (FastAPI matches in registration
# order; a literal segment must win over a path param).
@router.get("/people/{person_id}",
            responses={200: {"description": "Person metadata (cover, references, video_count)"},
                       404: {"description": "Person not found"}})
def person_detail(person_id: int):
    """Metadata-only person detail (NO bundled video list — the frontend loads
    videos via the paginated library endpoint). `video_count` is the distinct
    videos among the person's non-ignored faces (mirrors `list_people`)."""
    with make_session_factory(get_engine())() as s:
        try:
            p = s.get(Person, person_id)
        except (OverflowError, ValueError, DataError):
            p = None
        if p is None:
            return JSONResponse(error("not_found", "person not found"), status_code=404)
        video_count = s.scalar(
            select(func.count(func.distinct(Face.video_id)))
            .where(Face.person_id == person_id, Face.ignored == False)) or 0  # noqa: E712
        face_count = s.scalar(
            select(func.count(Face.id)).where(
                Face.person_id == person_id,
                Face.locked == True,  # noqa: E712
                Face.ignored == False,  # noqa: E712
            )
        ) or 0
        refs = [{"id": r.id, "crop_sha": r.crop_sha, "image_sha": r.image_sha,
                 "status": r.status}
                for r in s.scalars(
                    select(PersonReference).where(PersonReference.person_id == person_id)
                    .order_by(PersonReference.id))]
        return ok({"id": p.id, "name": p.name, "cover_crop_sha": p.cover_crop_sha,
                   "references": refs, "video_count": video_count,
                   "face_count": face_count})


@router.post("/people",
             responses={200: {"description": "Person created from a reference + confirmed clusters"},
                        400: {"description": "Blank name / length mismatch / oversize list"},
                        404: {"description": "Reference or cluster not found"},
                        409: {"description": "Stale cluster version (cluster_superseded)"}})
def create_person(name: str = Body(...),
                  reference_ids: list[int] | None = Body(None),
                  reference_id: int | None = Body(None),
                  cluster_ids: list[int] = Body(...), versions: list[int] = Body(...),
                  set_cover: bool = Body(True)):
    """Create a NEW person from one or more ready reference photos and confirm
    matching clusters onto it — ONE request transaction.  Accepts the new array
    form ``reference_ids`` or the legacy scalar ``reference_id`` (both forwarded
    to ``review.create_person_from_reference`` which normalises them).
    ReviewError → 400; missing ref/cluster → 404; version conflict → 409."""
    # Reference review ops are ML-free; importing at call time keeps boot ml-free.
    from framewise.faces import review as rv
    with make_session_factory(get_engine())() as s:
        try:
            res = rv.create_person_from_reference(
                s, name, cluster_ids, versions, set_cover=set_cover,
                reference_ids=reference_ids, reference_id=reference_id)
            s.commit()
        except rv.ReviewError as exc:
            return review_error_response(exc)
        except (OverflowError, ValueError, DataError):
            return JSONResponse(error("not_found", "resource not found"), status_code=404)
        person = s.get(Person, res["person_id"])
        return ok({"id": res["person_id"], "name": person.name,
                   "undo_token": res["undo_token"]})


@router.post("/people/{person_id}/references/{reference_id}/attach",
             responses={200: {"description": "Reference attached to the person"},
                        400: {"description": "Already attached elsewhere / validation error"},
                        404: {"description": "Person, reference, or cluster not found"},
                        409: {"description": "Stale cluster version (cluster_superseded)"}})
def attach_reference_endpoint(person_id: int, reference_id: int,
                              cluster_ids: list[int] = Body(...),
                              versions: list[int] = Body(...),
                              set_cover: bool = Body(True)):
    """Legacy single-reference attach: attach a ready reference to an EXISTING
    person + optionally adopt it as the cover + confirm clusters — ONE transaction.
    CARRY-FORWARD VALIDATION: reject a reference already attached to a DIFFERENT
    person.  Kept for back-compat; prefer ``POST /people/{id}/attach-references``
    for the multi-reference form."""
    from framewise.faces import review as rv
    with make_session_factory(get_engine())() as s:
        if not (0 < person_id <= _DATABASE_ID_MAX and
                0 < reference_id <= _DATABASE_ID_MAX and
                all(0 < cid <= _DATABASE_ID_MAX for cid in cluster_ids)):
            return JSONResponse(error("not_found", "resource not found"), status_code=404)
        try:
            ref = s.get(PersonReference, reference_id)
        except (OverflowError, ValueError, DataError):
            ref = None
        if ref is None:
            return JSONResponse(error("not_found", "resource not found"), status_code=404)
        # cross-person guard: a ref bound to another person can't be re-attached.
        if ref is not None and ref.person_id is not None and ref.person_id != person_id:
            return JSONResponse(
                error("reference_already_attached",
                      "reference is already attached to another person"),
                status_code=400)
        try:
            res = rv.attach_reference(
                s, person_id, cluster_ids, versions, set_cover=set_cover,
                reference_id=reference_id)
            s.commit()
        except rv.ReviewError as exc:
            return review_error_response(exc)
        except (OverflowError, ValueError, DataError):
            return JSONResponse(error("not_found", "resource not found"), status_code=404)
        return ok({"undo_token": res["undo_token"]})


@router.post("/people/{person_id}/attach-references",
             responses={200: {"description": "References attached to the person"},
                        400: {"description": "Already attached elsewhere / validation error"},
                        404: {"description": "Person, reference, or cluster not found"},
                        409: {"description": "Stale cluster version (cluster_superseded)"}})
def attach_references_endpoint(person_id: int,
                               reference_ids: list[int] = Body(...),
                               cluster_ids: list[int] = Body(...),
                               versions: list[int] = Body(...),
                               set_cover: bool = Body(True)):
    """Array attach: attach multiple ready references to an EXISTING person,
    optionally adopt the first one as the cover, and confirm matching clusters
    — ONE transaction.  CARRY-FORWARD VALIDATION: each reference must not be
    attached to a DIFFERENT person.  Returns a single ``undo_token`` that
    reverses all attachments atomically."""
    from framewise.faces import review as rv
    with make_session_factory(get_engine())() as s:
        if not (0 < person_id <= _DATABASE_ID_MAX and
                all(0 < rid <= _DATABASE_ID_MAX for rid in reference_ids) and
                all(0 < cid <= _DATABASE_ID_MAX for cid in cluster_ids)):
            return JSONResponse(error("not_found", "resource not found"), status_code=404)
        # cross-person guard for every supplied reference id
        for rid in reference_ids:
            try:
                ref = s.get(PersonReference, rid)
            except (OverflowError, ValueError, DataError):
                ref = None
            if ref is None:
                return JSONResponse(error("not_found", "resource not found"), status_code=404)
            if ref is not None and ref.person_id is not None and ref.person_id != person_id:
                return JSONResponse(
                    error("reference_already_attached",
                          f"reference {rid} is already attached to another person"),
                    status_code=400)
        try:
            res = rv.attach_reference(
                s, person_id, cluster_ids, versions, set_cover=set_cover,
                reference_ids=reference_ids)
            s.commit()
        except rv.ReviewError as exc:
            return review_error_response(exc)
        except (OverflowError, ValueError, DataError):
            return JSONResponse(error("not_found", "resource not found"), status_code=404)
        return ok({"undo_token": res["undo_token"]})


@router.delete("/people/{person_id}/references/{reference_id}",
               responses={200: {"description": "Reference deleted (biometric erase)"},
                          404: {"description": "Person or reference not found"}})
def delete_reference(person_id: int, reference_id: int):
    """Biometric erase: drop the `PersonReference` row + its embedding, unlink its
    REFERENCE + CROP artifacts ONLY when no other row references the sha (mirrors
    `sources.service._purge` reference-counting), and clear the person cover when
    it pointed at the deleted ref's crop. Returns `ok({deleted: True})`."""
    from framewise.contracts.paths import ArtifactKind, artifact_path
    data_dir = get_settings().data_dir
    with make_session_factory(get_engine())() as s:
        try:
            person = s.get(Person, person_id)
            ref = s.get(PersonReference, reference_id)
        except (OverflowError, ValueError, DataError):
            person = ref = None
        if person is None or ref is None:
            return JSONResponse(error("not_found", "reference not found"), status_code=404)

        crop_sha = ref.crop_sha
        image_sha = ref.image_sha
        # clear the cover when it pointed at this ref's crop (biometric unlink)
        if crop_sha is not None and person.cover_crop_sha == crop_sha:
            person.cover_crop_sha = None

        # delete the row + embedding FIRST so the reference-count below excludes it.
        s.delete(ref)
        s.flush()

        def _unlink_if_unreferenced(sha, kind, still_referenced):
            if not sha or still_referenced(sha):
                return
            try:
                artifact_path(data_dir, kind, sha).unlink(missing_ok=True)
            except (OSError, ValueError):
                pass

        # REFERENCE artifact: only other PersonReference rows can share its image_sha.
        _unlink_if_unreferenced(
            image_sha, ArtifactKind.REFERENCE,
            lambda sha: bool(s.scalar(select(func.count()).select_from(PersonReference)
                                      .where(PersonReference.image_sha == sha))))
        # CROP artifact: shared by Faces OR other PersonReferences.
        _unlink_if_unreferenced(
            crop_sha, ArtifactKind.CROP,
            lambda sha: bool(
                s.scalar(select(func.count()).select_from(Face).where(Face.crop_sha == sha))
                or s.scalar(select(func.count()).select_from(PersonReference)
                            .where(PersonReference.crop_sha == sha))))
        s.commit()
    return ok({"deleted": True})
