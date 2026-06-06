import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.db.models import Face
from framewise.faces import cluster_config as cfg
from framewise.faces.medoids import person_medoids
from framewise.faces.similarity import cosine_to_refs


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
    from framewise.contracts.embeddings import unpack_embedding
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
