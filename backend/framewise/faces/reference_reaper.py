"""Reaper for abandoned reference uploads and stale reference searches.

A reference row is "unattached" while ``person_id IS NULL`` — created by an
upload that the user never confirmed onto a person. These accumulate biometric
data + artifacts, so they are pruned once older than a TTL (default 24h). This
runs prune-on-write (on each upload) and periodically from the worker loop.

Terminal ``reference_searches`` rows (``status IN ('ready', 'failed')``) are
pruned once older than ``SEARCH_RESULT_TTL_DAYS`` days (default 7). Rows in
``pending`` or ``running`` status are never deleted by the reaper — a long-
running scan may still be live.

ML-free: pure SQLAlchemy + filesystem path math. ``now`` is injectable for tests.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import Face, PersonReference, ReferenceSearch
from framewise.media import reference_store

SEARCH_RESULT_TTL_DAYS: int = 7


def _as_aware_utc(dt: datetime) -> datetime:
    """Normalize a possibly-naive datetime (legacy database drops tzinfo on reload) to
    aware UTC so comparisons against an aware ``now`` never raise."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def reap_unattached_references(session: Session, ttl_hours: int = 24,
                               now: datetime | None = None,
                               data_dir: Path | None = None) -> int:
    """Delete unattached reference rows older than the TTL and clean up their
    on-disk pending temp files + REFERENCE/CROP artifacts.

    An artifact sha is unlinked only when no *surviving* reference row still
    references it (a row sharing the sha keeps the file). Returns the number of
    rows deleted. Caller commits.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    if data_dir is None:
        from framewise.config import get_settings
        data_dir = get_settings().data_dir
    data_dir = Path(data_dir)
    cutoff = now - timedelta(hours=ttl_hours)

    rows = list(session.scalars(
        select(PersonReference).where(PersonReference.person_id.is_(None))))
    stale = [r for r in rows if _as_aware_utc(r.created_at) < cutoff]
    if not stale:
        return 0

    stale_ids = {r.id for r in stale}
    image_shas = {r.image_sha for r in stale if r.image_sha}
    crop_shas = {r.crop_sha for r in stale if r.crop_sha}

    # Delete rows first so the "still referenced?" count below reflects survivors.
    for r in stale:
        session.delete(r)
    session.flush()

    def _ref_count(col, sha: str) -> int:
        return session.scalar(
            select(func.count()).select_from(PersonReference).where(col == sha)) or 0

    def _unlink(kind: ArtifactKind, sha: str) -> None:
        try:
            artifact_path(data_dir, kind, sha).unlink(missing_ok=True)
        except (OSError, ValueError):
            pass

    for sha in image_shas:
        if _ref_count(PersonReference.image_sha, sha) == 0:
            _unlink(ArtifactKind.REFERENCE, sha)
    for sha in crop_shas:
        # CROP is a shared namespace: a crop sha may be held by a surviving
        # reference's crop_sha OR by a Face row. Keep it if either still uses it.
        face_holds = session.scalar(
            select(func.count()).select_from(Face).where(Face.crop_sha == sha)) or 0
        if _ref_count(PersonReference.crop_sha, sha) == 0 and face_holds == 0:
            _unlink(ArtifactKind.CROP, sha)

    # Remove any leftover pending temp files for the reaped rows.
    for ref_id in stale_ids:
        reference_store.delete_pending(data_dir, ref_id)

    return len(stale_ids)


def reap_old_searches(session: Session,
                      ttl_days: int = SEARCH_RESULT_TTL_DAYS,
                      now: datetime | None = None) -> int:
    """Delete terminal ``reference_searches`` rows older than the TTL.

    Only rows with ``status IN ('ready', 'failed')`` are eligible — ``pending``
    and ``running`` rows are never touched even if older than the TTL (a long
    scan may still be active). Returns the number of rows deleted. Caller
    commits.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=ttl_days)
    terminal_statuses = ("ready", "failed")

    rows = list(session.scalars(
        select(ReferenceSearch).where(
            ReferenceSearch.status.in_(terminal_statuses)
        )
    ))
    stale = [r for r in rows if _as_aware_utc(r.created_at) < cutoff]
    if not stale:
        return 0

    for r in stale:
        session.delete(r)
    session.flush()

    return len(stale)
