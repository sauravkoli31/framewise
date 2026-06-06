import json

import numpy as np
from sklearn.cluster import HDBSCAN
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import l2_normalize, pack_embedding, unpack_embedding
from framewise.db.models import Face, FaceCluster, FaceConstraint, Person
from framewise.faces import cluster_config as cfg
from framewise.faces.medoids import person_medoids
from framewise.faces.similarity import cosine_to_refs, load_face_matrix


def assign_online(session: Session, video_id: int,
                  threshold: float = cfg.ASSIGN_COS) -> int:
    """Assign each unassigned, quality-passing face of `video_id` to the nearest
    existing person medoid if cosine >= threshold. Returns the number assigned.
    Faces with no match stay unassigned for the next batch recluster."""
    medoids = person_medoids(session)
    if not medoids:
        return 0
    pids = list(medoids.keys())
    refs = np.stack([medoids[p] for p in pids])           # (P, DIM)
    faces = session.scalars(
        select(Face).where(Face.video_id == video_id, Face.person_id.is_(None),
                           Face.embedding.is_not(None), Face.quality_flags == 0)
    ).all()
    assigned = 0
    for f in faces:
        vec = unpack_embedding(f.embedding)
        sims = cosine_to_refs(vec, refs)
        j = int(np.argmax(sims))
        if float(sims[j]) >= threshold:
            f.person_id = pids[j]
            assigned += 1
    session.flush()
    return assigned


def recluster(session: Session, *,
              min_cluster_size: int = cfg.HDBSCAN_MIN_CLUSTER_SIZE,
              min_samples: int | None = cfg.HDBSCAN_MIN_SAMPLES) -> dict:
    """Batch-cluster the currently-UNASSIGNED, quality-passing faces with HDBSCAN
    into new provisional Person + FaceCluster rows. Already-assigned faces (a
    person_id is authoritative) are untouched, so this is incremental and
    churn-free. HDBSCAN noise (-1) is left unassigned (needs_review).

    Honors CANNOT-link constraints: if two faces in the same HDBSCAN cluster
    are marked CANNOT-link by a user review op (eject), one is moved to a fresh
    label so they land in different persons. Skips faces with ignored=True."""
    ids, mat = load_face_matrix(session, Face.person_id.is_(None),
                                Face.quality_flags == 0,
                                Face.ignored == False)  # noqa: E712
    if len(ids) < min_cluster_size:
        return {"clustered": 0, "noise": len(ids)}
    # euclidean on unit vectors is monotonic with cosine; HDBSCAN's cosine path is slow/flaky.
    # allow_single_cluster=True: needed so a single-person clip (embeddings near-
    # identical, or truly identical for looped stills) forms one cluster instead of
    # all-noise — without it a single tight group is rejected entirely, and
    # single-person videos are common.
    # RISK (for Plan 2c calibration): when two DISTINCT identities have inter-group
    # cosine >= ~0.82 (twins / very similar relatives) this flag can collapse them
    # into one false-merged cluster — the failure the spec warns is "silent". For
    # typical ArcFace (unrelated-person cosine < 0.4) this is rare, and Plan 2c's
    # cannot-link/split review corrects it. Do NOT disable without an alternative
    # for the single-person case.
    labels = HDBSCAN(min_cluster_size=min_cluster_size, min_samples=min_samples,
                     metric="euclidean", copy=True,
                     allow_single_cluster=True).fit_predict(mat)
    labels = list(int(x) for x in labels)
    # --- enforce cannot-link: if two faces in the same cluster are cannot-linked,
    # move the second to a fresh label so they land in different persons ---
    cl_pairs = session.execute(
        select(FaceConstraint.face_a, FaceConstraint.face_b)
        .where(FaceConstraint.type == "CANNOT")).all()
    id_to_idx = {fid: k for k, fid in enumerate(ids)}
    next_label = max(labels) + 1 if labels else 0
    for a, b in cl_pairs:
        ia, ib = id_to_idx.get(a), id_to_idx.get(b)
        if ia is None or ib is None:
            continue
        if labels[ia] != -1 and labels[ia] == labels[ib]:
            labels[ib] = next_label   # split b out into its own cluster
            next_label += 1
    clustered = 0
    for label in sorted(set(labels) - {-1}):
        members = [i for i, lb in zip(ids, labels) if int(lb) == label]
        rows = mat[[k for k, lb in enumerate(labels) if int(lb) == label]]
        centroid = l2_normalize(np.mean(rows, axis=0))
        # medoid face = member whose embedding is closest to the centroid
        sims = rows @ centroid
        medoid_face = members[int(np.argmax(sims))]
        person = Person(name=f"Person {label + 1}")
        session.add(person); session.flush()
        cluster = FaceCluster(person_id=person.id, size=len(members), status="unreviewed",
                              centroid=pack_embedding(centroid),
                              medoid_face_ids=json.dumps([medoid_face]), version=1)
        session.add(cluster); session.flush()
        person.cover_face_id = medoid_face
        session.execute(
            Face.__table__.update().where(Face.id.in_(members))
            .values(person_id=person.id, cluster_id=cluster.id))
        clustered += len(members)
    session.flush()
    noise = len(ids) - clustered
    return {"clustered": clustered, "noise": noise}
