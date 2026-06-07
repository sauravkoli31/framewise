import json

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import l2_normalize, pack_embedding, unpack_embedding
from framewise.db.models import Face, FaceCluster, FaceConstraint, Person
from framewise.faces import cluster_config as cfg
from framewise.faces.medoids import person_medoids, person_representatives
from framewise.faces.similarity import cosine_to_refs, load_face_matrix


def assign_online(session: Session, video_id: int,
                  threshold: float = cfg.ASSIGN_COS) -> int:
    """Assign each unassigned, quality-passing face of `video_id` to the existing
    person whose nearest REPRESENTATIVE has cosine >= threshold (max over the
    person's k KMeans-medoid reps). Vectorized: one matmul over all reps with a
    rep->person index, then per-person max. Returns the number assigned."""
    reps = person_representatives(session)
    if not reps:
        return 0
    pids = list(reps.keys())
    blocks = [reps[p] for p in pids]
    rep_mat = np.concatenate(blocks, axis=0)                 # (sum_k, DIM)
    owner = np.concatenate([np.full(len(b), i) for i, b in enumerate(blocks)])
    faces = session.scalars(
        select(Face).where(Face.video_id == video_id, Face.person_id.is_(None),
                           Face.embedding.is_not(None), Face.quality_flags == 0)
    ).all()
    assigned = 0
    for f in faces:
        vec = unpack_embedding(f.embedding)
        sims = rep_mat @ vec                                 # (sum_k,)
        # per-person max via reduce: pick best person over its reps
        best_i, best_sim = -1, threshold
        for i in range(len(pids)):
            ps = float(sims[owner == i].max())
            if ps >= best_sim:
                best_i, best_sim = i, ps
        if best_i >= 0:
            f.person_id = pids[best_i]
            assigned += 1
    session.flush()
    return assigned


def _greedy_threshold_labels(mat: np.ndarray, threshold: float, min_cluster_size: int) -> list[int]:
    """Greedy single-pass grouping: each row joins the existing group whose
    running centroid it is most similar to, if that cosine >= threshold; else it
    seeds a new group. Membership is against the aggregate centroid (NOT any
    single member), so it does not chain distinct identities the way single-
    linkage does. Groups smaller than min_cluster_size become noise (-1).
    Returns a label per row (contiguous 0..K-1 for kept groups, -1 for noise)."""
    members: list[list[int]] = []
    sums: list[np.ndarray] = []
    assign: list[int] = [-1] * len(mat)
    for i in range(len(mat)):
        vec = mat[i]
        best, best_sim = -1, threshold
        for g in range(len(sums)):
            centroid = sums[g]
            sim = float(vec @ centroid) / (float(np.linalg.norm(centroid)) or 1.0)
            if sim >= best_sim:
                best, best_sim = g, sim
        if best == -1:
            sums.append(vec.copy()); members.append([i]); assign[i] = len(sums) - 1
        else:
            sums[best] = sums[best] + vec; members[best].append(i); assign[i] = best
    # keep only groups >= min_cluster_size, renumber contiguously, rest -> -1
    labels = [-1] * len(mat)
    nxt = 0
    for g, mem in enumerate(members):
        if len(mem) >= min_cluster_size:
            for idx in mem:
                labels[idx] = nxt
            nxt += 1
    return labels


def recluster(session: Session, *,
              min_cluster_size: int = cfg.HDBSCAN_MIN_CLUSTER_SIZE,
              threshold: float = cfg.CLUSTER_COS,
              min_samples: int | None = cfg.HDBSCAN_MIN_SAMPLES) -> dict:
    """Batch-cluster the currently-UNASSIGNED, quality-passing faces with
    deterministic greedy centroid-threshold grouping into new provisional
    Person + FaceCluster rows. Each face joins the existing group whose running
    centroid it is most similar to (cosine >= `threshold`), else it seeds a new
    group; membership is against the aggregate centroid, so distinct identities
    are NOT chained the way HDBSCAN single-linkage did. Already-assigned faces (a
    person_id is authoritative) are untouched, so this is incremental and
    churn-free. Groups smaller than `min_cluster_size` are left unassigned as
    noise (-1, needs_review). `min_samples` is accepted but unused (kept for
    backward compatibility).

    Honors CANNOT-link constraints: if two faces in the same group are marked
    CANNOT-link by a user review op (eject), one is moved to a fresh label so
    they land in different persons. Skips faces with ignored=True."""
    ids, mat = load_face_matrix(session, Face.person_id.is_(None),
                                Face.quality_flags == 0,
                                Face.ignored == False)  # noqa: E712
    if len(ids) < min_cluster_size:
        return {"clustered": 0, "noise": len(ids)}
    # Deterministic greedy centroid-threshold grouping: a face joins the group
    # whose aggregate centroid it is most similar to iff cosine >= threshold,
    # else seeds a new group. Membership against the centroid (not any single
    # member) avoids the single-linkage chaining that previously merged distinct
    # identities into one giant cluster. A single tight group still coalesces
    # (single-person clips), and unrelated faces (cosine < threshold) stay
    # separate or drop to noise (groups < min_cluster_size).
    labels = _greedy_threshold_labels(mat, threshold=threshold, min_cluster_size=min_cluster_size)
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
