import json
import secrets
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.db.models import ActionLog, Face, FaceCluster, Person


class ReviewError(Exception):
    pass


def _check_version(cluster: FaceCluster, expected: int) -> None:
    if cluster.version != expected:
        raise ReviewError(f"cluster_superseded: have v{cluster.version}, got v{expected}")


def _snapshot_faces(faces: list[Face]) -> list[dict]:
    return [{"id": f.id, "person_id": f.person_id, "cluster_id": f.cluster_id,
             "locked": f.locked, "ignored": f.ignored} for f in faces]


def _log(session: Session, kind: str, snapshot: dict) -> str:
    token = secrets.token_hex(8)
    snapshot["token"] = token
    session.add(ActionLog(kind=kind, snapshot=json.dumps(snapshot)))
    session.flush()
    return token


def name_cluster(session: Session, cluster_id: int, version: int,
                 name: str | None = None, person_id: int | None = None) -> dict:
    """Assign every face in the cluster to a person (existing `person_id` or a new
    one named `name`), LOCK them (person_id authoritative + locked=True), mark the
    cluster 'named', bump its version, and record an undo snapshot."""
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
    faces = list(session.scalars(select(Face).where(Face.cluster_id == cluster_id)))
    snap = {"kind": "name", "cluster_id": cluster_id, "faces": _snapshot_faces(faces),
            "created_person_id": (person.id if name and person_id is None else None)}
    for f in faces:
        f.person_id = person.id
        f.locked = True
    c.status = "named"
    c.version += 1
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
            "created_person_id": (person.id if target_person_id is None else None)}
    for f in faces:
        f.person_id = person.id
        f.locked = True
    for c in clusters:
        c.status = "named"
        c.version += 1
    token = _log(session, "merge", snap)
    session.flush()
    return {"undo_token": token, "person_id": person.id}
