import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import l2_normalize, unpack_embedding
from framewise.db.models import Face, PersonReference
from framewise.faces import cluster_config as cfg
from framewise.faces.core import representatives


def person_medoids(session: Session) -> dict[int, np.ndarray]:
    """Per-person representative embedding = L2-normalized mean of that person's
    QUALITY-PASSING faces (low-quality faces never represent a person). Returns
    {person_id: unit vec(DIM)}."""
    rows = session.execute(
        select(Face.person_id, Face.embedding)
        .where(Face.person_id.is_not(None), Face.embedding.is_not(None),
               Face.quality_flags == 0)
    ).all()
    acc: dict[int, list[np.ndarray]] = {}
    for pid, blob in rows:
        acc.setdefault(pid, []).append(unpack_embedding(blob))
    return {pid: l2_normalize(np.mean(np.stack(vs), axis=0)) for pid, vs in acc.items()}


def person_representatives(session: Session, k: int = cfg.REP_K,
                          min_support: int = cfg.REP_MIN_SUPPORT,
                          person_ids: set[int] | None = None,
                          include_references: bool = False) -> dict[int, np.ndarray]:
    """Up to `k` diverse unit representatives per person (KMeans-medoid over
    QUALITY-PASSING faces). Captures multi-modal appearance (glasses/lighting)
    without selecting outlier crops. Returns {person_id: (<=k, DIM) float32}.
    When `person_ids` is given, only those persons are considered (the rest are
    never loaded).

    When `include_references=True`, each person's ready attached reference
    embedding (PersonReference with person_id not null, status=='ready', embedding
    not null) is appended to that person's rep matrix AFTER the KMeans-medoid
    reps. References bypass min_support deliberately (explicit user input), but
    ONLY when this flag is True. This flag MUST remain False (the default) for
    auto-assign and auto-merge paths — references must never poison those paths."""
    q = (select(Face.person_id, Face.embedding)
         .where(Face.person_id.is_not(None), Face.embedding.is_not(None),
                Face.quality_flags == 0))
    if person_ids is not None:
        q = q.where(Face.person_id.in_(person_ids))
    rows = session.execute(q.order_by(Face.id)).all()
    acc: dict[int, list[np.ndarray]] = {}
    for pid, blob in rows:
        acc.setdefault(pid, []).append(unpack_embedding(blob))
    result = {pid: representatives(np.stack(vs).astype(np.float32), k, min_support)
              for pid, vs in acc.items()}

    if include_references:
        ref_q = (select(PersonReference.person_id, PersonReference.embedding)
                 .where(PersonReference.person_id.is_not(None),
                        PersonReference.status == "ready",
                        PersonReference.embedding.is_not(None)))
        if person_ids is not None:
            ref_q = ref_q.where(PersonReference.person_id.in_(person_ids))
        for ref_pid, ref_blob in session.execute(ref_q).all():
            ref_vec = unpack_embedding(ref_blob).reshape(1, -1).astype(np.float32)
            if ref_pid in result:
                result[ref_pid] = np.concatenate([result[ref_pid], ref_vec], axis=0)
            else:
                # A person with ONLY a reference and no quality faces gets a rep
                # entry SEEDED from the reference embedding(s). This makes the
                # "future suggestions" benefit real for reference-only persons —
                # they become eligible suggestion targets even before any face is
                # assigned. include_references is the explicit opt-in for this; the
                # auto-assign / auto-merge paths keep it False and never see refs.
                result[ref_pid] = ref_vec

    return result
