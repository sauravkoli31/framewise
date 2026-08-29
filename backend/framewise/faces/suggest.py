from pathlib import Path
import re
import unicodedata

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import l2_normalize, unpack_embedding
from framewise.db.models import Face, FaceCluster, Person, Source, Video
from framewise.faces import cluster_config as cfg
from framewise.faces.core import rank_person_matches
from framewise.faces.identity import confirmed_person_ids_subq
from framewise.faces.medoids import person_representatives


def _confidence(score: float) -> str:
    """Map a cosine score to a display tier. Cosine 0.45 is the auto-assign line,
    so a raw percentage would read as misleadingly weak; we show a label instead."""
    if score >= cfg.ASSIGN_COS:
        return "strong"
    if score >= cfg.SUGGEST_LIKELY_COS:
        return "likely"
    return "possible"


def _cluster_centroid(session: Session, c: FaceCluster | None) -> np.ndarray | None:
    """The cluster's stored unit centroid, or a recomputed one from its quality-
    passing faces if the column is empty (legacy clusters). None if neither."""
    if c is None:
        return None
    if c.centroid is not None:
        return unpack_embedding(c.centroid)
    rows = session.execute(
        select(Face.embedding).where(Face.cluster_id == c.id,
                                     Face.embedding.is_not(None),
                                     Face.quality_flags == 0)).all()
    if not rows:
        return None
    mat = np.stack([unpack_embedding(b) for (b,) in rows])
    return l2_normalize(mat.mean(axis=0))


def _name_tokens(value: str) -> tuple[str, ...]:
    """Case-fold words while treating punctuation and common filename
    separators as boundaries (``Alice.Smith`` -> ``alice smith``)."""
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return tuple(re.findall(r"[^\W_]+", normalized, flags=re.UNICODE))


def _contains_name(component: str, name: str) -> bool:
    component_tokens = _name_tokens(component)
    name_tokens = _name_tokens(name)
    width = len(name_tokens)
    return bool(width) and any(
        component_tokens[i:i + width] == name_tokens
        for i in range(len(component_tokens) - width + 1)
    )


def _cluster_path_components(session: Session,
                             cluster_ids: list[int]) -> dict[int, set[str]]:
    """Folder components below each configured source root, batched by cluster.

    This is lexical database evidence only: it performs no filesystem reads.
    Paths outside their recorded source root (or containing ``..``) contribute
    no evidence.
    """
    out = {cid: set() for cid in cluster_ids}
    if not cluster_ids:
        return out
    rows = session.execute(
        select(Face.cluster_id, Video.abs_path, Source.root_path)
        .join(Video, Video.id == Face.video_id)
        .join(Source, Source.id == Video.source_id)
        .where(Face.cluster_id.in_(cluster_ids))
        .distinct()
    )
    for cluster_id, abs_path, root_path in rows:
        try:
            relative = Path(abs_path).relative_to(Path(root_path))
        except ValueError:
            continue
        folder_parts = relative.parts[:-1]
        if ".." in folder_parts:
            continue
        out[cluster_id].update(folder_parts)
    return out


def cluster_suggestions(session: Session, cluster_ids: list[int], *,
                        top_k: int = cfg.SUGGEST_TOP_K,
                        floor: float = cfg.SUGGEST_COS) -> dict[int, list[dict]]:
    """For each cluster id, up to `top_k` ranked suggestions of which CONFIRMED
    person it likely is. Each face-derived candidate includes explicit match
    reasons; a matching folder name may promote it within (never across) its
    face-confidence band. Reps, names, and paths are each loaded once.
    Provisional (unconfirmed) persons are never suggested."""
    if not cluster_ids:
        return {}
    confirmed = set(session.scalars(confirmed_person_ids_subq()).all())
    if not confirmed:
        return {cid: [] for cid in cluster_ids}
    reps = person_representatives(session, person_ids=confirmed, include_references=True)
    if not reps:
        return {cid: [] for cid in cluster_ids}
    pids = list(reps.keys())
    blocks = [reps[p] for p in pids]
    rep_mat = np.concatenate(blocks, axis=0)
    owner = np.concatenate([np.full(len(b), i) for i, b in enumerate(blocks)])
    names = dict(session.execute(
        select(Person.id, Person.name).where(Person.id.in_(pids))).all())
    path_components = _cluster_path_components(session, cluster_ids)
    clusters = {c.id: c for c in session.scalars(
        select(FaceCluster).where(FaceCluster.id.in_(cluster_ids)))}
    out: dict[int, list[dict]] = {}
    for cid in cluster_ids:
        centroid = _cluster_centroid(session, clusters.get(cid))
        if centroid is None:
            out[cid] = []
            continue
        # Score every above-floor face candidate before applying top_k so path
        # corroboration can pull an otherwise fourth-ranked candidate into the
        # visible list. It can never introduce a below-floor candidate.
        ranked = rank_person_matches(centroid, rep_mat, owner, len(pids),
                                     len(pids), floor)
        suggestions: list[tuple[dict, float]] = []
        for i, score in ranked:
            person_id = pids[i]
            name = names.get(person_id, "")
            reasons = ["face"]
            if any(_contains_name(component, name)
                   for component in path_components.get(cid, ())):
                reasons.append("path_name")
            suggestions.append(({
                "person_id": person_id, "name": name,
                "score": round(score, 4),
                "confidence": _confidence(score),
                "match_reasons": reasons,
            }, score))
        band = {"possible": 0, "likely": 1, "strong": 2}
        suggestions.sort(key=lambda item: (
            -band[item[0]["confidence"]],
            -(item[1] + (cfg.SUGGEST_PATH_BOOST
                         if "path_name" in item[0]["match_reasons"] else 0.0)),
            item[0]["person_id"],
        ))
        out[cid] = [item for item, _score in suggestions[:top_k]]
    return out
