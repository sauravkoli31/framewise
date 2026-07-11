"""DB loader: converts unreviewed FaceCluster rows into ClusterCand objects.

No ML imports (no cv2, insightface, onnxruntime, sklearn).
Pure SQLAlchemy + numpy + stdlib.
"""
from __future__ import annotations

import json

import numpy as np
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import unpack_embedding
from framewise.contracts.enums import ClusterStatus
from framewise.db.models import Face, FaceCluster
from framewise.faces.reference_match import ClusterCand

# Maximum number of medoid crop_shas to include as sample_crops.
_MAX_SAMPLE_CROPS = 4


def load_candidates(
    session: Session,
    exclude_person_id: int | None,
) -> list[ClusterCand]:
    """Load all unreviewed clusters as :class:`ClusterCand` objects.

    Args:
        session:           Open SQLAlchemy session.
        exclude_person_id: If set, clusters with ``person_id == exclude_person_id``
                           are excluded (used to avoid suggesting the person being
                           searched for against themselves).

    Returns:
        List of :class:`ClusterCand` with populated ``medoid_vecs``.
        Clusters with no usable medoid embeddings (quality_flags != 0 or NULL
        embedding) are silently skipped.
    """
    # ------------------------------------------------------------------
    # 1. Fetch all unreviewed clusters (optionally excluding one person).
    # ------------------------------------------------------------------
    stmt = select(FaceCluster).where(FaceCluster.status == ClusterStatus.UNREVIEWED.value)
    if exclude_person_id is not None:
        stmt = stmt.where(
            (FaceCluster.person_id.is_(None)) | (FaceCluster.person_id != exclude_person_id)
        )
    clusters = session.scalars(stmt).all()
    if not clusters:
        return []

    # ------------------------------------------------------------------
    # 2. Gather all medoid face IDs across every cluster in one pass so
    #    we can bulk-fetch faces.
    # ------------------------------------------------------------------
    cluster_medoid_ids: dict[int, list[int]] = {}
    all_medoid_ids: set[int] = set()
    for c in clusters:
        if not c.medoid_face_ids:
            cluster_medoid_ids[c.id] = []
            continue
        try:
            ids = json.loads(c.medoid_face_ids)
        except (json.JSONDecodeError, TypeError):
            ids = []
        cluster_medoid_ids[c.id] = ids
        all_medoid_ids.update(ids)

    if not all_medoid_ids:
        return []

    # ------------------------------------------------------------------
    # 3. Bulk-fetch the medoid face rows we need (quality_flags==0 and
    #    embedding NOT NULL only).
    # ------------------------------------------------------------------
    face_stmt = select(Face).where(
        Face.id.in_(list(all_medoid_ids)),
        Face.quality_flags == 0,
        Face.embedding.is_not(None),
        Face.ignored == False,  # noqa: E712 — an untagged medoid must not score its old cluster
    )
    faces_by_id: dict[int, Face] = {f.id: f for f in session.scalars(face_stmt).all()}

    # ------------------------------------------------------------------
    # 4. Live counts among ALL faces that belong to each cluster (not just
    #    medoids): distinct video_ids for video_count, and face rows for size —
    #    FaceCluster.size is frozen at creation and goes stale after ejects.
    # ------------------------------------------------------------------
    cluster_ids_list = [c.id for c in clusters]
    vc_stmt = (
        select(Face.cluster_id,
               func.count(Face.video_id.distinct()).label("vc"),
               func.count(Face.id).label("fc"))
        .where(Face.cluster_id.in_(cluster_ids_list))
        .group_by(Face.cluster_id)
    )
    vc_rows = session.execute(vc_stmt).all()
    video_counts: dict[int, int] = {row.cluster_id: row.vc for row in vc_rows}
    face_counts: dict[int, int] = {row.cluster_id: row.fc for row in vc_rows}

    # ------------------------------------------------------------------
    # 5. Build ClusterCand for each cluster that has usable medoid vecs.
    # ------------------------------------------------------------------
    results: list[ClusterCand] = []
    for c in clusters:
        medoid_ids = cluster_medoid_ids.get(c.id, [])
        usable_faces = [faces_by_id[fid] for fid in medoid_ids if fid in faces_by_id]
        if not usable_faces:
            continue

        vecs = np.stack(
            [unpack_embedding(f.embedding) for f in usable_faces]
        ).astype(np.float32)   # (M, 512)

        sample_crops = [f.crop_sha for f in usable_faces[:_MAX_SAMPLE_CROPS]]

        results.append(ClusterCand(
            cluster_id=c.id,
            version=c.version,
            size=face_counts.get(c.id, 0),
            hero_sha=c.hero_sha,
            sample_crops=sample_crops,
            video_count=video_counts.get(c.id, 0),
            medoid_vecs=vecs,
        ))

    return results
