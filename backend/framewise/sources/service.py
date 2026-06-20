import json
from pathlib import Path

from sqlalchemy import select, delete as sa_delete, func, text
from sqlalchemy.orm import Session

from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import (Source, Video, PreviewFrame, DetectionFrame,
                                  Face, WatchHistory, FaceConstraint, FaceCluster,
                                  Person, Job, JobLog, PersonReference)

# Postgres advisory-lock namespace serializing a single source's SCAN_SOURCE
# against its purge/delete. Without it, a scan that upserts videos while
# purge_source deletes them leaves rows referencing the source when we delete it
# (videos_source_id_fkey violation — observed when deleting a source mid-rebuild).
# Distinct from faces.handlers.RECLUSTER_LOCK_KEY. scan_source holds the peer lock.
SOURCE_OP_LOCK_NS = 815433


class SourceError(Exception):
    pass


def _validate_sub_path(sub_path: str, roots: list[Path]) -> Path:
    """A source must be an existing directory whose realpath is inside an
    allowlisted boot-time root. Returns the resolved (canonical) path or raises.

    ``sub_path`` may be **absolute** (resolved as-is) or **relative** — a plain
    name like ``"Family"`` or ``"Family/2024"`` is joined to each allowlisted
    root (so it means ``<root>/Family``). This matches the Settings UI, which
    asks for a folder *under the configured media roots*.

    This is the directory-registration counterpart to the file-serving
    chokepoint ``framewise.contracts.pathsafety.resolve_under_roots``. Both
    enforce the same boundary (realpath must be inside an allowlisted root), but
    differ deliberately: that helper rejects symlinks (TOCTOU defense for serving
    file *bytes*), whereas here we *resolve and store the canonical realpath*, so
    a symlinked source dir pointing inside an allowlisted root (a common NAS
    setup) is allowed and any later swap can't widen the boundary — we persist
    the resolved path, not the symlink. Escape via symlink/``..`` is impossible
    because the realpath (post-join) is what's checked against the roots."""
    if not roots:
        raise SourceError("no source roots configured")
    p = Path(sub_path)
    # absolute -> as-is; relative -> joined under each allowlisted root
    candidates = [p.resolve()] if p.is_absolute() else [(root / p).resolve() for root in roots]
    dirs = [c for c in candidates if c.is_dir()]
    if not dirs:
        raise SourceError("not a directory")
    for real in dirs:
        for root in roots:
            rroot = root.resolve()
            if real == rroot or rroot in real.parents:
                return real
    raise SourceError("path is outside the allowlisted source roots")


def add_source(session: Session, sub_path: str, label: str,
               roots: list[Path], type: str = "local") -> Source:
    real = _validate_sub_path(sub_path, roots)
    src = Source(label=label, root_path=str(real), type=type)
    session.add(src)
    session.flush()
    return src


def list_sources(session: Session) -> list[Source]:
    return list(session.scalars(select(Source).order_by(Source.id)))


def purge_source(session: Session, source_id: int, data_dir: Path, *,
                 keep_source: bool) -> dict:
    """Remove ALL application data derived from a source: its videos and their
    frames/faces/watch-history/jobs, any Person/FaceCluster left with no faces
    (people/clusters can span sources), and the thumbnail/crop/frame artifact files
    (only shas no longer referenced by any surviving row — artifacts are
    content-addressed and may be shared). The source's files on disk are NEVER
    touched. Raises SourceError if missing. With keep_source=False the Source row
    is removed too (Delete); with keep_source=True it stays (Rescan, which
    re-enqueues a scan afterwards)."""
    src = session.get(Source, source_id)
    if src is None:
        raise SourceError("source not found")

    # Serialize against a concurrent SCAN_SOURCE for this source on Postgres
    # (see SOURCE_OP_LOCK_NS). Txn-scoped — released when the caller commits — so a
    # scan can't insert videos between our video-delete and the source-delete.
    if session.bind.dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:ns, :sid)"),
                        {"ns": SOURCE_OP_LOCK_NS, "sid": source_id})

    video_ids = [v for (v,) in session.execute(
        select(Video.id).where(Video.source_id == source_id)).all()]
    counts = {"videos": len(video_ids), "thumbnails": 0, "preview_frames": 0,
              "detection_frames": 0, "crops": 0, "heroes": 0, "references": 0,
              "people_removed": 0, "clusters_removed": 0}

    if video_ids:
        thumb = {s for (s,) in session.execute(
            select(Video.thumbnail_sha).where(Video.id.in_(video_ids))).all() if s}
        prev = {s for (s,) in session.execute(
            select(PreviewFrame.image_sha).where(PreviewFrame.video_id.in_(video_ids))).all() if s}
        det = {s for (s,) in session.execute(
            select(DetectionFrame.image_sha).where(DetectionFrame.video_id.in_(video_ids))).all() if s}
        crop = {s for (s,) in session.execute(
            select(Face.crop_sha).where(Face.video_id.in_(video_ids))).all() if s}
        person_ids = {p for (p,) in session.execute(
            select(Face.person_id).where(Face.video_id.in_(video_ids),
                                         Face.person_id.is_not(None))).all()}
        cluster_ids = {c for (c,) in session.execute(
            select(Face.cluster_id).where(Face.video_id.in_(video_ids),
                                          Face.cluster_id.is_not(None))).all()}

        # Delete FaceConstraints via a SELECT subquery, not a materialized list of
        # face ids: a large library has tens of thousands of faces, and
        # `.in_(python_list)` binds one parameter per id, overflowing SQLite's
        # SQLITE_MAX_VARIABLE_NUMBER ("too many SQL variables"). The subquery keeps
        # only the (small) video_ids list as bound parameters.
        face_id_subq = select(Face.id).where(Face.video_id.in_(video_ids))
        session.execute(sa_delete(FaceConstraint).where(
            FaceConstraint.face_a.in_(face_id_subq) | FaceConstraint.face_b.in_(face_id_subq)))
        session.execute(sa_delete(WatchHistory).where(WatchHistory.video_id.in_(video_ids)))
        session.execute(sa_delete(PreviewFrame).where(PreviewFrame.video_id.in_(video_ids)))
        session.execute(sa_delete(Face).where(Face.video_id.in_(video_ids)))
        session.execute(sa_delete(DetectionFrame).where(DetectionFrame.video_id.in_(video_ids)))
        session.execute(sa_delete(JobLog).where(JobLog.video_id.in_(video_ids)))
        # jobs reference video_id inside a JSON payload — filter in Python
        vset = set(video_ids)
        for job in session.scalars(select(Job)).all():
            try:
                if json.loads(job.payload or "{}").get("video_id") in vset:
                    session.delete(job)
            except (ValueError, TypeError):
                pass
        session.execute(sa_delete(Video).where(Video.source_id == source_id))
        session.flush()

        # orphan cleanup — only remove people/clusters with no faces left anywhere
        # Collect hero shas from clusters that will be deleted (for artifact purge below)
        orphaned_hero_shas = set()
        for cid in cluster_ids:
            if not session.scalar(select(func.count()).select_from(Face).where(Face.cluster_id == cid)):
                hero_sha = session.scalar(select(FaceCluster.hero_sha).where(FaceCluster.id == cid))
                if hero_sha:
                    orphaned_hero_shas.add(hero_sha)
                session.execute(sa_delete(FaceCluster).where(FaceCluster.id == cid))
                counts["clusters_removed"] += 1
        # Collect reference image/crop shas from PersonReferences tied to orphaned persons
        orphaned_ref_image_shas = set()
        orphaned_ref_crop_shas = set()
        for pid in person_ids:
            if not session.scalar(select(func.count()).select_from(Face).where(Face.person_id == pid)):
                # Collect reference shas before deleting the person's references
                for ref_img, ref_crop in session.execute(
                    select(PersonReference.image_sha, PersonReference.crop_sha).where(
                        PersonReference.person_id == pid)).all():
                    if ref_img:
                        orphaned_ref_image_shas.add(ref_img)
                    if ref_crop:
                        orphaned_ref_crop_shas.add(ref_crop)
                session.execute(sa_delete(PersonReference).where(PersonReference.person_id == pid))
                session.execute(sa_delete(FaceCluster).where(FaceCluster.person_id == pid))
                session.execute(sa_delete(Person).where(Person.id == pid))
                counts["people_removed"] += 1
            else:
                p = session.get(Person, pid)   # survives; null a dangling cover
                if p and p.cover_face_id is not None and session.get(Face, p.cover_face_id) is None:
                    p.cover_face_id = None
        session.flush()

        # artifact files — unlink only shas no remaining row references
        def _purge(shas, kind, still_referenced):
            n = 0
            for sha in shas:
                if not still_referenced(sha):
                    try:
                        artifact_path(data_dir, kind, sha).unlink(missing_ok=True)
                        n += 1
                    except (OSError, ValueError):
                        pass
            return n
        counts["thumbnails"] = _purge(thumb, ArtifactKind.THUMB,
            lambda s: session.scalar(select(func.count()).select_from(Video).where(Video.thumbnail_sha == s)))
        counts["preview_frames"] = _purge(prev, ArtifactKind.PREVIEW,
            lambda s: session.scalar(select(func.count()).select_from(PreviewFrame).where(PreviewFrame.image_sha == s)))
        counts["detection_frames"] = _purge(det, ArtifactKind.DETECTION,
            lambda s: session.scalar(select(func.count()).select_from(DetectionFrame).where(DetectionFrame.image_sha == s)))
        counts["crops"] = _purge(crop, ArtifactKind.CROP,
            lambda s: (
                session.scalar(select(func.count()).select_from(Face).where(Face.crop_sha == s)) or
                session.scalar(select(func.count()).select_from(PersonReference).where(PersonReference.crop_sha == s))
            ))
        counts["heroes"] = _purge(orphaned_hero_shas, ArtifactKind.HERO,
            lambda s: session.scalar(select(func.count()).select_from(FaceCluster).where(FaceCluster.hero_sha == s)))
        counts["references"] = _purge(orphaned_ref_image_shas, ArtifactKind.REFERENCE,
            lambda s: session.scalar(select(func.count()).select_from(PersonReference).where(PersonReference.image_sha == s)))
        # Also purge any crop artifacts that were exclusively held by orphaned references
        # (already deleted above) and not referenced by any Face or remaining PersonReference
        counts["crops"] += _purge(orphaned_ref_crop_shas - crop, ArtifactKind.CROP,
            lambda s: (
                session.scalar(select(func.count()).select_from(Face).where(Face.crop_sha == s)) or
                session.scalar(select(func.count()).select_from(PersonReference).where(PersonReference.crop_sha == s))
            ))

    if not keep_source:
        session.execute(sa_delete(Source).where(Source.id == source_id))
    session.flush()
    return counts
