import json
import secrets
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.enums import ClusterStatus
from framewise.contracts.envelope import error
from framewise.db.models import (
    ActionLog, Face, FaceCluster, FaceConstraint, Person, PersonReference,
)

# cap on how many clusters a single confirm op may touch (UI safety bound)
MAX_CONFIRM_CLUSTERS = 500


class ReviewError(Exception):
    pass


def review_error_response(exc: ReviewError) -> JSONResponse:
    """Map a ReviewError to an envelope response: version conflicts -> 409,
    not-found -> 404, every other validation failure -> 400. Shared by every
    router endpoint that surfaces review-op failures (clusters + people)."""
    msg = str(exc)
    if "cluster_superseded" in msg:
        return JSONResponse(error("cluster_superseded", msg), status_code=409)
    if "not found" in msg:
        return JSONResponse(error("not_found", msg), status_code=404)
    return JSONResponse(error("review_error", msg), status_code=400)


def _check_version(cluster: FaceCluster, expected: int) -> None:
    if cluster.version != expected:
        raise ReviewError(f"cluster_superseded: have v{cluster.version}, got v{expected}")


def _snapshot_faces(faces: list[Face]) -> list[dict]:
    return [{"id": f.id, "person_id": f.person_id, "cluster_id": f.cluster_id,
             "locked": f.locked, "ignored": f.ignored} for f in faces]


def _snapshot_clusters(clusters: list[FaceCluster]) -> list[dict]:
    """Capture pre-mutation cluster state (version + status + person_id) so undo
    can restore it exactly rather than guessing version-1."""
    return [{"id": c.id, "version": c.version, "status": c.status,
             "person_id": c.person_id} for c in clusters]


def _log(session: Session, kind: str, snapshot: dict) -> str:
    token = secrets.token_hex(8)
    # copy (don't mutate the caller's dict) and embed the undo token
    payload = {**snapshot, "token": token}
    session.add(ActionLog(kind=kind, snapshot=json.dumps(payload)))
    session.flush()
    return token


def name_cluster(session: Session, cluster_id: int, version: int,
                 name: str | None = None, person_id: int | None = None,
                 face_ids: list[int] | None = None) -> dict:
    """Assign faces in the cluster to a person (existing `person_id` or a new one
    named `name`), LOCK them (person_id authoritative + locked=True), mark the
    cluster 'named', bump its version, and record an undo snapshot.

    When `face_ids` is None (default): assign EVERY face in the cluster.
    When `face_ids` is provided: assign ONLY those faces (stray ids that don't
    belong to this cluster are ignored), and eject every OTHER face in the cluster
    back to unsorted (person_id/cluster_id NULL, unlocked) + add CANNOT-link
    constraints to a kept representative — all in ONE transaction with a SINGLE
    version bump and a SINGLE undo token that reverses the whole operation."""
    c = session.get(FaceCluster, cluster_id)
    if c is None:
        raise ReviewError("cluster not found")
    _check_version(c, version)
    if person_id is not None:
        person = session.get(Person, person_id)
        if person is None:
            raise ReviewError("person not found")
    elif name:
        person = Person(name=name); session.add(person); session.flush()
    else:
        raise ReviewError("name or person_id required")
    all_faces = list(session.scalars(select(Face).where(Face.cluster_id == cluster_id)))

    if face_ids is None:
        assigned, ejected = all_faces, []
    else:
        keep = set(face_ids)
        assigned = [f for f in all_faces if f.id in keep]
        ejected = [f for f in all_faces if f.id not in keep]
        if not assigned:
            raise ReviewError("no matching faces to assign")

    # one snapshot covering BOTH the assigned faces and the ejected faces so a
    # single undo restores the entire operation
    snap = {"kind": "name", "cluster_id": cluster_id,
            "faces": _snapshot_faces(assigned + ejected),
            "clusters": _snapshot_clusters([c]),
            "created_person_id": (person.id if name and person_id is None else None),
            "constraints": []}
    for f in assigned:
        f.person_id = person.id
        f.locked = True
    rep = assigned[0].id if assigned else None
    for f in ejected:
        f.person_id = None
        f.cluster_id = None
        f.locked = False
        if rep is not None:
            session.add(FaceConstraint(face_a=f.id, face_b=rep, type="CANNOT"))
            snap["constraints"].append([f.id, rep])
    c.status = ClusterStatus.NAMED.value
    c.version += 1
    c.person_id = person.id                 # point the cluster at the canonical person
    if name and person_id is None and c.medoid_face_ids:
        person.cover_face_id = json.loads(c.medoid_face_ids)[0]   # thumbnail for the UI
    token = _log(session, "name", snap)
    session.flush()
    return {"undo_token": token, "person_id": person.id, "cluster_version": c.version}


def merge_clusters(session: Session, cluster_ids: list[int], versions: list[int],
                   target_name: str | None = None, target_person_id: int | None = None) -> dict:
    """Union all faces of the given clusters under one person (existing or new)
    and LOCK them; mark all source clusters 'named' + bump versions. Undo-logged."""
    if len(cluster_ids) != len(versions) or len(cluster_ids) < 2:
        raise ReviewError("need >=2 clusters with matching versions")
    clusters = []
    for cid, ver in zip(cluster_ids, versions):
        c = session.get(FaceCluster, cid)
        if c is None:
            raise ReviewError(f"cluster {cid} not found")
        _check_version(c, ver)
        clusters.append(c)
    if target_person_id is not None:
        person = session.get(Person, target_person_id)
        if person is None:
            raise ReviewError("person not found")
    else:
        person = Person(name=target_name or "Merged"); session.add(person); session.flush()
    faces = list(session.scalars(select(Face).where(Face.cluster_id.in_(cluster_ids))))
    snap = {"kind": "merge", "cluster_ids": cluster_ids, "faces": _snapshot_faces(faces),
            "clusters": _snapshot_clusters(clusters),
            "created_person_id": (person.id if target_person_id is None else None)}
    for f in faces:
        f.person_id = person.id
        f.locked = True
    for c in clusters:
        c.status = ClusterStatus.NAMED.value
        c.version += 1
        c.person_id = person.id             # point each cluster at the canonical person
    if target_person_id is None and clusters[0].medoid_face_ids:
        person.cover_face_id = json.loads(clusters[0].medoid_face_ids)[0]
    token = _log(session, "merge", snap)
    session.flush()
    return {"undo_token": token, "person_id": person.id,
            "cluster_versions": {c.id: c.version for c in clusters}}


def eject_faces(session: Session, cluster_id: int, version: int,
                face_ids: list[int]) -> dict:
    """Pull `face_ids` out of a cluster: set them unassigned (person_id/cluster_id
    NULL) and add CANNOT-link constraints between each ejected face and a kept
    representative so a future recluster won't re-merge them. Bumps version.
    Snapshots cluster state BEFORE mutation for undo."""
    c = session.get(FaceCluster, cluster_id)
    if c is None:
        raise ReviewError("cluster not found")
    _check_version(c, version)
    all_faces = list(session.scalars(select(Face).where(Face.cluster_id == cluster_id)))
    eject_set = set(face_ids)
    ejected = [f for f in all_faces if f.id in eject_set]
    kept = [f for f in all_faces if f.id not in eject_set]
    if not ejected:
        raise ReviewError("no matching faces to eject")
    snap = {"kind": "eject", "cluster_id": cluster_id,
            "clusters": _snapshot_clusters([c]),
            "faces": _snapshot_faces(ejected),
            "constraints": []}
    rep = kept[0].id if kept else None
    for f in ejected:
        f.person_id = None
        f.cluster_id = None
        if rep is not None:
            session.add(FaceConstraint(face_a=f.id, face_b=rep, type="CANNOT"))
            snap["constraints"].append([f.id, rep])
    c.version += 1
    token = _log(session, "eject", snap)
    session.flush()
    return {"undo_token": token, "ejected": len(ejected)}


def mark_not_a_person(session: Session, cluster_id: int, version: int) -> dict:
    """Flag the cluster's faces as `ignored` (excluded from clustering/review/
    filter) and unassign them; mark the cluster 'ignored'. Undo-logged.
    Snapshots cluster state BEFORE mutation for undo."""
    c = session.get(FaceCluster, cluster_id)
    if c is None:
        raise ReviewError("cluster not found")
    _check_version(c, version)
    faces = list(session.scalars(select(Face).where(Face.cluster_id == cluster_id)))
    snap = {"kind": "not_a_person", "cluster_id": cluster_id,
            "clusters": _snapshot_clusters([c]),
            "faces": _snapshot_faces(faces)}
    for f in faces:
        f.ignored = True
        f.person_id = None
        f.cluster_id = None
    c.status = ClusterStatus.IGNORED.value
    c.version += 1
    token = _log(session, "not_a_person", snap)
    session.flush()
    return {"undo_token": token}


def untag_video_faces(session: Session, video_id: int, *,
                      person_id: int | None = None,
                      cluster_id: int | None = None) -> dict:
    """Untag a person/group from a SINGLE video: mark all of its non-ignored
    faces in that video as ignored and detach them (person_id/cluster_id -> None),
    so it stops surfacing for that video (people list, search, suggestions).
    Video-scoped only — other videos keep the person. Undo-logged with a faces
    snapshot the generic `undo` restores; no cluster/version change."""
    q = select(Face).where(Face.video_id == video_id, Face.ignored == False)  # noqa: E712
    if person_id is not None:
        q = q.where(Face.person_id == person_id)
    elif cluster_id is not None:
        q = q.where(Face.cluster_id == cluster_id)
    else:
        raise ReviewError("untag requires person_id or cluster_id")
    faces = list(session.scalars(q))
    if not faces:
        raise ReviewError("no matching faces to untag")
    snap = {"kind": "untag_video", "video_id": video_id, "faces": _snapshot_faces(faces)}
    for f in faces:
        f.ignored = True
        f.person_id = None
        f.cluster_id = None
    token = _log(session, "untag_video", snap)
    session.flush()
    return {"undo_token": token, "untagged": len(faces)}


def bulk_assign(session: Session, cluster_ids: list[int], versions: list[int],
                person_id: int) -> dict:
    """Assign every face of the given clusters to an existing person + lock.
    Undo-logged. Snapshots cluster states BEFORE mutation for undo.
    (The long-tail-of-tiny-clusters fast path for the UI.)"""
    if len(cluster_ids) != len(versions):
        raise ReviewError("cluster_ids and versions length mismatch")
    person = session.get(Person, person_id)
    if person is None:
        raise ReviewError("person not found")
    clusters = []
    for cid, ver in zip(cluster_ids, versions):
        c = session.get(FaceCluster, cid)
        if c is None:
            raise ReviewError(f"cluster {cid} not found")
        _check_version(c, ver)
        clusters.append(c)
    faces = list(session.scalars(select(Face).where(Face.cluster_id.in_(cluster_ids))))
    snap = {"kind": "bulk_assign", "cluster_ids": cluster_ids,
            "clusters": _snapshot_clusters(clusters),
            "faces": _snapshot_faces(faces)}
    for f in faces:
        f.person_id = person_id
        f.locked = True
    for c in clusters:
        c.status = ClusterStatus.NAMED.value
        c.version += 1
        c.person_id = person_id             # point each cluster at the target person
    token = _log(session, "bulk_assign", snap)
    session.flush()
    return {"undo_token": token}


def _load_ready_reference(session: Session, reference_id: int) -> PersonReference:
    ref = session.get(PersonReference, reference_id)
    if ref is None:
        raise ReviewError("reference not found")
    if ref.status != "ready":
        raise ReviewError("reference not ready")
    return ref


def _resolve_reference_ids(reference_ids: list[int] | None,
                           reference_id: int | None) -> list[int]:
    """Normalise the multi/single reference arguments into a list.
    Callers may pass either ``reference_ids`` (new array form) or the legacy
    ``reference_id`` (single int).  Exactly one must be provided and the
    resolved list must be non-empty."""
    if reference_ids is not None:
        ids = list(reference_ids)
        if not ids:
            raise ReviewError("no references provided")
        return ids
    if reference_id is not None:
        return [reference_id]
    raise ReviewError("reference_ids (or reference_id) required")


def _confirm_clusters(session: Session, cluster_ids: list[int], versions: list[int],
                      person_id: int) -> tuple[list[dict], list[dict]]:
    """Version-check every cluster, then assign+lock ALL their faces to `person_id`,
    mark each cluster 'named', bump its version, and point it at the person.
    Mirrors `bulk_assign`'s cluster-locking. Snapshots faces+clusters BEFORE
    mutating them and returns those pre-mutation snapshots so the caller can store
    a single undo entry that restores the prior state."""
    clusters: list[FaceCluster] = []
    for cid, ver in zip(cluster_ids, versions):
        c = session.get(FaceCluster, cid)
        if c is None:
            raise ReviewError(f"cluster {cid} not found")
        _check_version(c, ver)
        clusters.append(c)
    faces: list[Face] = []
    if cluster_ids:
        faces = list(session.scalars(select(Face).where(Face.cluster_id.in_(cluster_ids))))
    # snapshot BEFORE mutation so undo restores prior person/cluster/locked state
    faces_snap = _snapshot_faces(faces)
    clusters_snap = _snapshot_clusters(clusters)
    for f in faces:
        f.person_id = person_id
        f.locked = True
    for c in clusters:
        c.status = ClusterStatus.NAMED.value
        c.version += 1
        c.person_id = person_id
    return faces_snap, clusters_snap


def create_person_from_reference(session: Session, name: str,
                                 cluster_ids: list[int], versions: list[int],
                                 set_cover: bool = True,
                                 *,
                                 reference_ids: list[int] | None = None,
                                 reference_id: int | None = None) -> dict:
    """Create a NEW person from one or more ready reference photos and confirm
    matching clusters onto it, in ONE transaction.  Accepts ``reference_ids``
    (new array form) **or** the legacy ``reference_id`` (single int — wrapped
    transparently).  Cover is seeded from the first ready reference when
    ``set_cover`` is True.  Fully reversed by ``undo`` (which deletes the
    created person, restores faces/clusters, and detaches ALL references)."""
    ids = _resolve_reference_ids(reference_ids, reference_id)
    if len(cluster_ids) != len(versions):
        raise ReviewError("cluster_ids and versions length mismatch")
    if len(cluster_ids) > MAX_CONFIRM_CLUSTERS:
        raise ReviewError("too many clusters")
    if not name or not name.strip():
        raise ReviewError("name required")
    refs = [_load_ready_reference(session, rid) for rid in ids]
    # cross-person guard (mirrors the attach endpoints): a reference already
    # attached to a person must not be silently re-parented onto a new one.
    for ref in refs:
        if ref.person_id is not None:
            raise ReviewError(
                f"reference_already_attached: reference {ref.id} is already "
                "attached to a person")
    person = Person(name=name)
    session.add(person)
    session.flush()
    ref_prev = [[ref.id, ref.person_id] for ref in refs]
    for ref in refs:
        ref.person_id = person.id
    if set_cover and refs:
        person.cover_crop_sha = refs[0].crop_sha
    faces_snap, clusters_snap = _confirm_clusters(session, cluster_ids, versions, person.id)
    snap = {"kind": "create_from_reference",
            "faces": faces_snap,
            "clusters": clusters_snap,
            "created_person_id": person.id,
            "reference_ids": ids,
            "reference_prev_person": ref_prev,
            "prev_cover_crop_sha": None,
            "cover_changed": set_cover}
    token = _log(session, "create_from_reference", snap)
    session.flush()
    return {"undo_token": token, "person_id": person.id}


def attach_reference(session: Session, person_id: int,
                     cluster_ids: list[int], versions: list[int],
                     set_cover: bool,
                     *,
                     reference_ids: list[int] | None = None,
                     reference_id: int | None = None) -> dict:
    """Attach one or more ready references to an EXISTING person, optionally
    adopt the first one as the cover, and confirm matching clusters onto the
    person — all in ONE transaction.  Accepts ``reference_ids`` (new array
    form) **or** the legacy ``reference_id`` (single int — wrapped
    transparently).  ``cluster_ids`` MAY be empty (attach + cover only).
    Fully reversed by ``undo`` (restores the prior cover, restores
    faces/clusters, and detaches ALL references; the person itself is kept)."""
    ids = _resolve_reference_ids(reference_ids, reference_id)
    if len(cluster_ids) != len(versions):
        raise ReviewError("cluster_ids and versions length mismatch")
    if len(cluster_ids) > MAX_CONFIRM_CLUSTERS:
        raise ReviewError("too many clusters")
    person = session.get(Person, person_id)
    if person is None:
        raise ReviewError("person not found")
    refs = [_load_ready_reference(session, rid) for rid in ids]
    prev_cover = person.cover_crop_sha
    ref_prev = [[ref.id, ref.person_id] for ref in refs]
    for ref in refs:
        ref.person_id = person.id
    if set_cover and refs:
        person.cover_crop_sha = refs[0].crop_sha
    faces_snap, clusters_snap = _confirm_clusters(session, cluster_ids, versions, person.id)
    snap = {"kind": "attach_reference",
            "faces": faces_snap,
            "clusters": clusters_snap,
            "reference_ids": ids,
            "reference_prev_person": ref_prev,
            "cover_person_id": person.id,
            "prev_cover_crop_sha": prev_cover,
            "cover_changed": set_cover}
    token = _log(session, "attach_reference", snap)
    session.flush()
    return {"undo_token": token}


def undo(session: Session, token: str) -> dict:
    """Reverse a logged review action by restoring the snapshotted face state,
    restoring snapshotted cluster state (version + status + person_id), and
    removing any constraints the action created. Idempotent-guarded by `undone`."""
    log = session.scalar(
        select(ActionLog).where(ActionLog.snapshot.like(f'%"token": "{token}"%'),
                                ActionLog.undone == False))  # noqa: E712
    if log is None:
        raise ReviewError("unknown or already-undone token")
    snap = json.loads(log.snapshot)
    # exact-token re-verify (defensive: the LIKE match above is a substring query)
    if snap.get("token") != token:
        raise ReviewError("unknown or already-undone token")
    # recreate persons an auto_merge removed (must precede face/cluster restore:
    # foreign_keys=ON requires the referenced person row to exist first)
    from datetime import datetime
    for ps in snap.get("removed_persons", []):
        existing = session.get(Person, ps["id"])
        if existing is None:
            p = Person(id=ps["id"], name=ps["name"], cover_face_id=ps.get("cover_face_id"))
            if ps.get("created_at"):
                p.created_at = datetime.fromisoformat(ps["created_at"])
            session.add(p)
        elif ps.get("created_at") and existing.created_at \
                and existing.created_at.isoformat() != ps["created_at"]:
            # id was reused by a DIFFERENT person since the merge: reattaching the
            # snapshotted faces here would corrupt that person. Refuse loudly.
            raise ReviewError(f"undo_unsafe: person id {ps['id']} was reused")
    session.flush()
    # restore face state
    for fs in snap.get("faces", []):
        f = session.get(Face, fs["id"])
        if f is not None:
            f.person_id = fs["person_id"]
            f.cluster_id = fs["cluster_id"]
            f.locked = fs["locked"]
            f.ignored = fs["ignored"]
    # restore cluster state (version + status + person_id) from snapshot
    for cs in snap.get("clusters", []):
        c = session.get(FaceCluster, cs["id"])
        if c is not None:
            c.version = cs["version"]
            c.status = cs["status"]
            c.person_id = cs["person_id"]
    # remove cannot-link constraints this action created (eject)
    for a, b in snap.get("constraints", []):
        for con in session.scalars(
            select(FaceConstraint).where(FaceConstraint.face_a == a,
                                         FaceConstraint.face_b == b,
                                         FaceConstraint.type == "CANNOT")):
            session.delete(con)
    created = snap.get("created_person_id")
    # detach references this action attached: restore each one's PRIOR owner
    # (None for a fresh upload; the rows stay 'ready'). MUST precede the
    # created_person_id deletion below — with foreign_keys=ON the reference FK
    # to a created person must be cleared before that person row is removed.
    # Back-compat: old snapshots stored a scalar "reference_id"; new ones store
    # a list "reference_ids". Snapshots predating "reference_prev_person" fall
    # back to detaching (prior behavior).
    _ref_ids: list[int] = (
        snap.get("reference_ids")
        or ([snap["reference_id"]] if snap.get("reference_id") is not None else [])
    )
    _ref_prev: dict[int, int | None] = {
        int(rid): pid for rid, pid in snap.get("reference_prev_person", [])}
    for _rid in _ref_ids:
        _ref = session.get(PersonReference, _rid)
        if _ref is not None:
            _ref.person_id = _ref_prev.get(_rid)
    # restore the owning person's prior cover, but skip when that person is the
    # one about to be deleted (created_person_id) — don't touch a doomed row.
    if snap.get("cover_changed") and created is None:
        owner = session.get(Person, snap.get("cover_person_id"))
        if owner is not None:
            owner.cover_crop_sha = snap.get("prev_cover_crop_sha")
    # drop the auto-created (now orphaned) person, if this action created one.
    # Faces + clusters were restored above to their pre-action person, so nothing
    # references it anymore.
    if created is not None:
        p = session.get(Person, created)
        if p is not None:
            session.delete(p)
    log.undone = True
    session.flush()
    return {"undone": snap.get("kind")}
