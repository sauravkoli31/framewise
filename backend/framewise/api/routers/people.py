from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, func

from framewise.api.deps import get_engine
from framewise.config import get_settings
from framewise.contracts.envelope import error, ok
from framewise.db.models import Person, Face, PersonReference
from framewise.db.session import make_session_factory
from framewise.faces.identity import confirmed_person_ids_subq

router = APIRouter()


@router.get("/people",
            responses={200: {"description": "Confirmed people with non-ignored faces, by face count"}})
def list_people():
    # Only USER-CONFIRMED people (named/merged) are listed — provisional persons
    # auto-created by clustering are internal plumbing and stay hidden. Face count
    # still includes every non-ignored face (locked + later auto-assigned ones).
    with make_session_factory(get_engine())() as s:
        rows = s.execute(
            select(Person.id, Person.name, Person.cover_face_id, func.count(Face.id),
                   func.count(func.distinct(Face.video_id)))
            .join(Face, Face.person_id == Person.id)
            .where(Face.ignored == False,  # noqa: E712
                   Person.id.in_(confirmed_person_ids_subq()))
            .group_by(Person.id).order_by(func.count(Face.id).desc())
        ).all()
        cover_ids = [cover for _, _, cover, _, _ in rows if cover is not None]
        crops: dict[int, str] = {}
        if cover_ids:
            crops = {fid: sha for fid, sha in s.execute(
                select(Face.id, Face.crop_sha).where(Face.id.in_(cover_ids))).all()}
        # video_count = distinct videos the person appears in (shown on the card
        # instead of the raw face/image count); face_count kept for compatibility.
        items = [{"id": pid, "name": name, "cover_face_id": cover,
                  "cover_crop_sha": crops.get(cover) if cover is not None else None,
                  "face_count": n, "video_count": vcount}
                 for pid, name, cover, n, vcount in rows]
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
        except (OverflowError, ValueError):
            p = None
        if p is None:
            return JSONResponse(error("not_found", "person not found"), status_code=404)
        p.name = cleaned
        s.commit()
        return ok({"id": p.id, "name": p.name})


@router.post("/people/references",
             responses={200: {"description": "Reference accepted; embed job enqueued"},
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
    with make_session_factory(get_engine())() as s:
        reap_unattached_references(s, data_dir=data_dir)
        s.commit()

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
    with make_session_factory(get_engine())() as s:
        ref = PersonReference(status="pending")
        s.add(ref)
        s.flush()                     # assign id for the pending temp path
        reference_store.write_pending(data_dir, ref.id, raw)
        enqueue(s, JobType.EMBED_REFERENCE, {"reference_id": ref.id})
        ref_id = ref.id
        s.commit()
    return ok({"reference_id": ref_id, "status": "pending"})


@router.get("/people/references/{reference_id}",
            responses={200: {"description": "Reference status + (when ready) artifacts"},
                       404: {"description": "Reference not found"}})
def reference_status(reference_id: int):
    with make_session_factory(get_engine())() as s:
        try:
            ref = s.get(PersonReference, reference_id)
        except (OverflowError, ValueError):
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
    from framewise.contracts.embeddings import unpack_embedding
    from framewise.faces.reference_candidates import load_candidates
    from framewise.faces.reference_match import rank_clusters_for_reference

    # Clamp top_k into [1, cap] server-side (defends against huge client values).
    top_k = max(1, min(top_k, _MATCHES_TOP_K_CAP))

    with make_session_factory(get_engine())() as s:
        try:
            ref = s.get(PersonReference, reference_id)
        except (OverflowError, ValueError):
            ref = None
        if ref is None:
            return JSONResponse(error("not_found", "reference not found"), status_code=404)
        if ref.status != "ready" or ref.embedding is None:
            return JSONResponse(error("not_ready", "reference is not ready"), status_code=409)

        try:
            candidates = load_candidates(s, exclude_person_id=person_id)
        except (OverflowError, ValueError):
            # A huge person_id that can't map to a row excludes nothing.
            candidates = load_candidates(s, exclude_person_id=None)

        ref_vec = unpack_embedding(ref.embedding)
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
