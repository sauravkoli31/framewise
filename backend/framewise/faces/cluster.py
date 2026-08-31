import json
from collections import defaultdict

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import l2_normalize, embedding_vector, embedding_array
from framewise.contracts.enums import ClusterStatus
from framewise.db.models import Face, FaceCluster, FaceConstraint, Person
from framewise.faces import cluster_config as cfg
from framewise.faces.core import (
    enforce_cannot_link,
    greedy_threshold_labels,
    two_stage_labels,
)
from framewise.faces.medoids import person_representatives
from framewise.faces.similarity import load_face_matrix_with_video


def select_video_face_reps(embeddings, det_scores, quality_flags,
                           *, threshold: float = cfg.CLUSTER_COS):
    """Group a video's face detections into distinct faces and pick one
    representative detection per group (the single crop to keep for that face).

    `embeddings`: list of L2-normalized float32[512]; `det_scores`: list[float];
    `quality_flags`: list[int] (0 == passing). Returns `(labels, reps)`:
    `labels[i]` is the group of detection i (every detection is grouped —
    min_cluster_size=1, no noise), and `reps[label]` is the index of that
    group's representative = highest det_score among quality_flags==0 members,
    else highest det_score overall."""
    if not embeddings:
        return [], {}
    mat = np.asarray(embeddings, dtype=np.float32)
    labels = greedy_threshold_labels(mat, threshold=threshold, min_cluster_size=1)
    groups: dict[int, list[int]] = defaultdict(list)   # single O(N) pass
    for i, lb in enumerate(labels):
        groups[lb].append(i)
    reps: dict[int, int] = {}
    for g, members in groups.items():
        passing = [i for i in members if quality_flags[i] == 0]
        reps[g] = max(passing or members, key=lambda i: det_scores[i])
    return labels, reps


def assign_online(session: Session, video_id: int,
                  threshold: float = cfg.ASSIGN_COS) -> int:
    """Assign each unassigned, quality-passing face of `video_id` to the existing
    person whose nearest REPRESENTATIVE has cosine >= threshold (max over the
    person's k KMeans-medoid reps). Vectorized: one matmul over all reps with
    per-person segment offsets, then per-person max via reduceat. Also joins the
    face to that person's
    best-matching cluster (by stored centroid) so per-video tiles and the
    cluster's distinct-video count include auto-assigned appearances — a face
    with person_id set but cluster_id NULL is invisible to both. Returns the
    number assigned."""
    reps = person_representatives(session)
    if not reps:
        return 0
    pids = list(reps.keys())
    blocks = [reps[p] for p in pids]
    rep_mat = np.concatenate(blocks, axis=0)                 # (sum_k, DIM)
    # reps are stacked contiguously per person; segment offsets let us take the
    # per-person max with one np.maximum.reduceat (mirrors auto_merge_persons)
    # instead of a boolean-masked max per person per face.
    counts = np.array([len(b) for b in blocks])
    starts = np.concatenate(([0], np.cumsum(counts)[:-1]))   # per-person offsets
    faces = session.scalars(
        select(Face).where(Face.video_id == video_id, Face.person_id.is_(None),
                           Face.embedding.is_not(None), Face.quality_flags == 0)
    ).all()
    # person -> [(cluster_id, unit centroid | None)] for cluster attachment
    person_clusters: dict[int, list[tuple[int, np.ndarray | None]]] = {}
    for cid, pid, packed in session.execute(
            select(FaceCluster.id, FaceCluster.person_id, FaceCluster.centroid)
            .where(FaceCluster.person_id.in_(pids))).all():
        person_clusters.setdefault(pid, []).append(
            (cid, embedding_array(packed) if packed is not None else None))
    assigned = 0
    for f in faces:
        vec = embedding_array(f.embedding)
        sims = rep_mat @ vec                                 # (sum_k,)
        # per-person max via segment reduceat, then pick the best person. The
        # former loop's `>=` tie-break lets a LATER person win an exact tie, so
        # take the LAST argmax (argmax on the reversed segment maxima).
        seg_max = np.maximum.reduceat(sims, starts)          # (persons,)
        best_i = len(seg_max) - 1 - int(np.argmax(seg_max[::-1]))
        if float(seg_max[best_i]) >= threshold:
            pid = pids[best_i]
            f.person_id = pid
            cands = person_clusters.get(pid, [])
            if cands:   # most-similar centroid wins; centroid-less legacy rows last
                f.cluster_id = max(
                    cands, key=lambda t: -1.0 if t[1] is None else float(t[1] @ vec))[0]
            assigned += 1
    session.flush()
    return assigned


def cluster_video_unassigned(
    session: Session,
    video_id: int,
    group_labels: dict[int, int],
    min_cluster_size: int = cfg.HDBSCAN_MIN_CLUSTER_SIZE,
) -> int:
    """Create provisional review clusters for one video's unmatched groups."""
    if not group_labels:
        return 0
    faces = session.scalars(
        select(Face).where(
            Face.id.in_(group_labels),
            Face.video_id == video_id,
            Face.person_id.is_(None),
            Face.embedding.is_not(None),
            Face.quality_flags == 0,
            Face.ignored == False,  # noqa: E712
        )
    ).all()
    groups: dict[int, list[Face]] = defaultdict(list)
    for face in faces:
        groups[group_labels[face.id]].append(face)

    created = 0
    for label in sorted(groups):
        members = groups[label]
        if len(members) < min_cluster_size:
            continue
        rows = np.stack([embedding_array(face.embedding) for face in members])
        centroid = l2_normalize(np.mean(rows, axis=0))
        medoid_face = members[int(np.argmax(rows @ centroid))]
        person = Person(name=f"Person {label + 1}")
        session.add(person)
        session.flush()
        cluster = FaceCluster(
            person_id=person.id,
            size=len(members),
            status=ClusterStatus.UNREVIEWED.value,
            centroid=embedding_vector(centroid),
            medoid_face_ids=json.dumps([medoid_face.id]),
            version=1,
        )
        session.add(cluster)
        session.flush()
        person.cover_face_id = medoid_face.id
        for face in members:
            face.person_id = person.id
            face.cluster_id = cluster.id
        created += 1
    session.flush()
    return created


def recluster(session: Session, *,
              min_cluster_size: int = cfg.HDBSCAN_MIN_CLUSTER_SIZE,
              threshold: float = cfg.CLUSTER_COS,
              intra_threshold: float = cfg.INTRA_CLUSTER_COS,
              min_samples: int | None = cfg.HDBSCAN_MIN_SAMPLES) -> dict:
    """Batch-cluster the currently-UNASSIGNED, quality-passing faces into new
    provisional Person + FaceCluster rows using TWO-STAGE clustering. Stage 1
    consolidates each video's faces at the lenient `intra_threshold` and averages
    each per-video identity into one centroid; stage 2 clusters those per-video
    centroids cross-video at `threshold` (greedy centroid-linkage). Per-video
    averaging cancels per-frame drift (blur/angle/lighting) that previously split
    one person into many clusters, while the cross-video step keeps distinct
    identities apart (they are near-orthogonal in embedding space). Already-
    assigned faces (a person_id is authoritative) are untouched, so this is
    incremental and churn-free. Final clusters smaller than `min_cluster_size`
    are left unassigned as noise (-1). `min_samples` is accepted but unused (kept
    for backward compatibility).

    Honors CANNOT-link constraints: if two faces in the same group are marked
    CANNOT-link by a user review op (eject), one is moved to a fresh label so
    they land in different persons. Skips faces with ignored=True."""
    ids, video_ids, mat = load_face_matrix_with_video(
        session, Face.person_id.is_(None),
        Face.quality_flags == 0,
        Face.ignored == False)  # noqa: E712
    if len(ids) < min_cluster_size:
        return {"clustered": 0, "noise": len(ids)}
    # Two-stage grouping: per-video consolidation at intra_threshold (averaged to
    # one centroid per per-video identity), then cross-video greedy centroid-
    # linkage at threshold. Membership against aggregate centroids (not any single
    # member) avoids single-linkage chaining; the per-video average is what
    # collapses the same person's many micro-clusters within a clip into one.
    # Returns per-row labels (contiguous 0..K-1, -1 = noise) just like before.
    labels = two_stage_labels(mat, video_ids, intra_threshold=intra_threshold,
                              cross_threshold=threshold, min_cluster_size=min_cluster_size)
    # enforce CANNOT-link constraints (face ids -> row indices, then pure core)
    cl_pairs = session.execute(
        select(FaceConstraint.face_a, FaceConstraint.face_b)
        .where(FaceConstraint.type == "CANNOT")).all()
    id_to_idx = {fid: k for k, fid in enumerate(ids)}
    labels = enforce_cannot_link(
        labels, [(id_to_idx[a], id_to_idx[b]) for a, b in cl_pairs
                 if a in id_to_idx and b in id_to_idx])
    # single O(N) pass grouping label -> row indices (was two O(N) comprehensions
    # per label = O(K*N)); row order per label is preserved (ascending row index).
    label_rows: dict[int, list[int]] = defaultdict(list)
    for k, lb in enumerate(labels):
        ilb = int(lb)
        if ilb != -1:
            label_rows[ilb].append(k)
    clustered = 0
    for label in sorted(label_rows):
        row_idxs = label_rows[label]
        members = [ids[k] for k in row_idxs]
        rows = mat[row_idxs]
        centroid = l2_normalize(np.mean(rows, axis=0))
        # medoid face = member whose embedding is closest to the centroid
        sims = rows @ centroid
        medoid_face = members[int(np.argmax(sims))]
        person = Person(name=f"Person {label + 1}")
        session.add(person); session.flush()
        cluster = FaceCluster(person_id=person.id, size=len(members),
                              status=ClusterStatus.UNREVIEWED.value,
                              centroid=embedding_vector(centroid),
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
