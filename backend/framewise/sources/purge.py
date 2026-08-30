"""Set-based, library-wide, chunked source purge (§P1.3–P1.4).

The redesigned purge separates two concerns that the legacy ``service.purge_source``
fused together:

  * **Which artifact files are now garbage** — answered by :func:`orphan_shas`, a
    pure set-based, library-wide computation. An artifact (thumbnail / crop /
    preview / detection frame / cluster hero / reference image) is content-addressed
    by sha and may be referenced across sources; a sha is garbage only if NO
    surviving row in ANY holder table references it. This module computes that with
    one correlated membership query per holder — never per-sha, never ``EXCEPT``,
    never scoped to a single source (the cross-source data-loss guard).

  * **Deleting a source's derived rows** — done by :func:`purge_source_derived`
    with chunked, FK-ordered, per-chunk-committed deletes. It does NOT unlink any
    files (that is deferred to the GC sweeper); instead a later GC stage reclaims
    the orphans library-wide from the on-disk sha set.

The legacy ``service.purge_source`` is left in place until its callers are swapped
over in a later task.

PORT NOTE (reconciled to current master schema): master grew a ``PersonReference``
model (``reference`` workflow) that is ALSO content-addressed — it holds a CROP sha
(``crop_sha``) and a REFERENCE sha (``image_sha``) — plus the ``ArtifactKind.REFERENCE``
kind. The :data:`HOLDERS` map below therefore lists ``PersonReference`` as a second
CROP holder and the sole REFERENCE holder, mirroring EXACTLY the reference-counting
in master's ``service.purge_source._purge`` (its CROP ``still_referenced`` lambda
counts ``Face.crop_sha`` OR ``PersonReference.crop_sha``; its REFERENCE lambda
counts ``PersonReference.image_sha``). ``Person.cover_crop_sha`` is a denormalised
copy of a Face/PersonReference crop sha and is NOT an independent holder (legacy
purge does not count it either), so it is intentionally absent. ``PersonReference``
is keyed to ``people.id`` (people span sources) — NOT to videos/sources — so it is a
LIBRARY-WIDE holder for orphan accounting but is NOT a source-scoped derived row;
:func:`purge_source_derived` correctly does not delete it.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import delete as sa_delete, distinct, select, text, update as sa_update
from sqlalchemy.orm import Session

from framewise.contracts.paths import ArtifactKind
from framewise.db.models import (
    DetectionFrame, Face, FaceCluster, FaceConstraint, Job, JobLog, Person,
    PersonReference, PreviewFrame, Video, WatchHistory,
)
from framewise.jobs.sql import payload_int_match

# Every content-addressed artifact kind mapped to the ORM column(s) that may
# reference its sha. To union ALL holders for a kind, list every column here.
# This mirrors exactly the reference-counting in master's ``service.purge_source``
# (each ``still_referenced`` lambda counts these same columns). On CURRENT master
# there IS a PersonReference model + a REFERENCE kind, so:
#   * CROP has TWO holders — faces.crop_sha OR person_references.crop_sha
#     (legacy counts both; a crop shared with a surviving reference is not garbage)
#   * REFERENCE has one holder — person_references.image_sha
# Keep this the single source of truth for "which rows keep a sha alive" —
# orphan_shas and the GC sweeper both read it.
HOLDERS: dict[ArtifactKind, list] = {
    ArtifactKind.THUMB: [Video.thumbnail_sha],
    ArtifactKind.CROP: [Face.crop_sha, PersonReference.crop_sha],
    ArtifactKind.PREVIEW: [PreviewFrame.image_sha],
    ArtifactKind.DETECTION: [DetectionFrame.image_sha],
    ArtifactKind.HERO: [FaceCluster.hero_sha],
    ArtifactKind.REFERENCE: [PersonReference.image_sha],
}


def source_artifact_candidates(
    session: Session, source_id: int,
) -> dict[ArtifactKind, set[str]]:
    """Snapshot content-addressed artifacts derived from one source.

    The snapshot is taken before the source rows are purged.  It is only a bounded
    list of candidates: callers must still run :func:`orphan_shas` after the row
    purge so a SHA shared with another source is never unlinked.
    """
    video_ids = select(Video.id).where(Video.source_id == source_id)

    def _values(column, criterion) -> set[str]:
        return {
            value
            for (value,) in session.execute(
                select(distinct(column)).where(criterion, column.is_not(None))
            ).all()
            if value
        }

    candidates = {
        ArtifactKind.THUMB: _values(
            Video.thumbnail_sha, Video.source_id == source_id
        ),
        ArtifactKind.PREVIEW: _values(
            PreviewFrame.image_sha, PreviewFrame.video_id.in_(video_ids)
        ),
        ArtifactKind.DETECTION: _values(
            DetectionFrame.image_sha, DetectionFrame.video_id.in_(video_ids)
        ),
        ArtifactKind.CROP: _values(
            Face.crop_sha, Face.video_id.in_(video_ids)
        ),
        ArtifactKind.HERO: {
            value
            for (value,) in session.execute(
                select(distinct(FaceCluster.hero_sha))
                .join(Face, Face.cluster_id == FaceCluster.id)
                .where(
                    Face.video_id.in_(video_ids),
                    FaceCluster.hero_sha.is_not(None),
                )
            ).all()
            if value
        },
    }
    return {kind: shas for kind, shas in candidates.items() if shas}


def orphan_shas(session: Session, kind: ArtifactKind,
                candidate_shas: set[str]) -> set[str]:
    """Return the subset of ``candidate_shas`` referenced by NO surviving row,
    LIBRARY-WIDE, unioning every holder table for ``kind``.

    Correctness contract (the data-loss guard): the "still referenced" check spans
    *all* rows in *all* holder tables for the kind, with NO source scoping. A sha
    shared by another source's surviving row — or by a surviving PersonReference —
    is therefore never returned as an orphan. The complement (still-referenced) is
    what we subtract, so a sha is only an orphan when it survives in zero holders.

    Cost contract: at most one membership query per holder column — O(holders),
    invariant under candidate count (NOT one query per sha, no per-sha COUNT). The
    caller passes a bounded candidate set (a purge chunk's worth) so the bound
    parameters stay well under the legacy database variable limit.
    """
    if not candidate_shas:
        return set()
    holders = HOLDERS.get(kind)
    if not holders:
        raise ValueError(f"no artifact holders mapped for kind {kind!r}")

    still_referenced: set[str] = set()
    for col in holders:
        # SELECT DISTINCT col FROM <holder> WHERE col IN (:candidates)
        # One query per holder. DISTINCT keeps the result set tiny (≤ candidates).
        rows = session.execute(
            select(distinct(col)).where(col.in_(candidate_shas))
        ).all()
        still_referenced.update(s for (s,) in rows if s is not None)
        # short-circuit: once every candidate is accounted for, no holder left can
        # change the answer.
        if still_referenced >= candidate_shas:
            break
    return candidate_shas - still_referenced


@dataclass
class PurgeResult:
    """Outcome of :func:`purge_source_derived`.

    The integer fields count the rows removed per table (this invocation, summed
    across chunks). ``done`` is True when the source has no derived rows left
    (idempotent terminus). NO files are unlinked here — the deferred artifact GC
    sweeper owns orphan reclamation (computed library-wide from the ON-DISK sha set,
    not from this purge), so the purge does NOT return an orphan-candidate set.
    """
    videos: int = 0
    faces: int = 0
    detection_frames: int = 0
    preview_frames: int = 0
    watch_history: int = 0
    face_constraints: int = 0
    job_logs: int = 0
    jobs: int = 0
    face_clusters: int = 0
    people: int = 0
    done: bool = False


def _source_video_ids(session: Session, source_id: int) -> list[int]:
    return [v for (v,) in session.execute(
        select(Video.id).where(Video.source_id == source_id)).all()]


def _delete_chunked(session: Session, table, where_clause, chunk_size: int,
                    on_chunk: Callable[[], None] | None = None) -> int:
    """Delete rows matching ``where_clause`` from ``table`` in ``chunk_size`` batches,
    COMMITTING after each batch (bounds locks / WAL growth). Returns the total rows
    deleted. Resumable: each chunk is its own committed unit, so a crash mid-loop
    leaves a consistent prefix that a re-run continues from.

    The per-chunk DELETE targets a bounded id slice — ``WHERE id IN (SELECT id …
    WHERE <clause> LIMIT n)`` — so it never materialises a huge id list and never
    binds one parameter per row (which would overflow legacy database's variable limit).

    ``on_chunk`` (if given) is invoked AFTER each chunk's commit — the load-bearing
    per-chunk ownership fence. It runs BEFORE the next DELETE is issued, so if it
    raises (the caller has lost the op / wants to abort), the purge stops within ONE
    chunk: the committed prefix is consistent and no further row is deleted under a
    stale lease. We call it even after the terminal empty chunk so a single-chunk
    table still re-asserts ownership before the next table."""
    total = 0
    pk = table.id
    while True:
        slice_ids = select(pk).where(where_clause).limit(chunk_size).scalar_subquery()
        res = session.execute(sa_delete(table).where(pk.in_(slice_ids)))
        n = res.rowcount or 0
        session.commit()
        total += n
        # Per-chunk fence: re-assert ownership AFTER the commit, BEFORE the next
        # DELETE. A raise here aborts with the just-committed chunk durable.
        if on_chunk is not None:
            on_chunk()
        if n == 0:
            break
    return total


def purge_source_derived(
    session: Session,
    source_id: int,
    *,
    chunk_size: int = 5000,
    on_progress: Callable[["PurgeResult"], None] | None = None,
    on_chunk: Callable[[], None] | None = None,
) -> PurgeResult:
    """Delete ALL of a source's *derived* rows in FK-safe order, committing per
    chunk, WITHOUT deleting the Source row and WITHOUT unlinking any files.

    FK-safe delete order (faces.frame_id → detection_frames.id forces faces before
    frames; face_constraints.face_* → faces forces constraints before faces; the
    rest reference videos):

        face_constraints → faces → preview_frames / detection_frames /
        watch_history / job_logs → videos → empty face_clusters →
        unreachable people (no faces, no clusters, no references)

    PersonReference rows are NOT touched here: they are keyed to ``people.id`` (people
    span sources), not to videos/sources, so they are library-wide reference data and
    not a source's derived rows. A surviving PersonReference therefore keeps its
    crop/image shas alive across a purge — see :data:`HOLDERS` / :func:`orphan_shas`.

    Jobs are NOT FK-bound to videos (the video id lives inside the JSON payload),
    so deleting videos can't violate any constraint on jobs; we still remove the
    source's video-scoped jobs with ONE set-based delete (replacing the legacy
    O(all-jobs) Python scan), and we do it LAST since nothing depends on it.

    Idempotent / resumable: re-running continues from whatever rows remain. ``done``
    is True when the source has no derived rows left. NO file is unlinked here, and
    the purge does NOT compute orphan shas — the deferred artifact GC sweeper owns
    orphan reclamation (it derives orphans library-wide from the ON-DISK sha set via
    :func:`orphan_shas`, batched under the legacy database variable limit). Computing them here
    was dead weight (both callers discarded the result) AND a failure mode: it bound
    the whole source's sha set into one ``IN (...)`` and overflowed legacy database's
    bound-variable limit mid-purge on a large source — exactly the case this feature
    targets.

    ``on_progress`` (if given) is called with the running ``PurgeResult`` after each
    table's chunked deletes complete — for lease renewal / progress logging.

    ``on_chunk`` (if given) is called after EACH chunk's commit, BEFORE the next
    DELETE, across every table — the per-chunk ownership fence. A raise from it
    aborts the purge within one chunk (the committed prefix stays consistent), so a
    long single-table purge can't keep deleting after the op was taken away.
    """
    result = PurgeResult()

    # The set of video ids is only needed to scope the (FK-unbound) job delete below.
    # We do NOT snapshot candidate shas for orphan computation — see the docstring:
    # GC owns orphan reclamation from disk, so this purge just deletes rows.
    video_ids = _source_video_ids(session, source_id)

    # Scope faces via a CORRELATED SUBQUERY over the source's videos — never a
    # materialised Python id list bound into IN(...). Binding the id list would
    # overflow legacy database's bound-variable limit on exactly the large source this purge
    # targets (the same failure mode as the removed orphan snapshot).
    _source_video_subq = select(Video.id).where(Video.source_id == source_id)

    def _scope_faces():
        return Face.video_id.in_(_source_video_subq)

    # --- FK-safe chunked deletes, committing per chunk -----------------------
    # 1) face_constraints (ref faces). Scope via the source's faces (subquery, not a
    #    materialised id list — avoids legacy database's variable limit on big libraries).
    face_id_subq = select(Face.id).where(_scope_faces())
    result.face_constraints = _delete_chunked(
        session, FaceConstraint,
        FaceConstraint.face_a.in_(face_id_subq) | FaceConstraint.face_b.in_(face_id_subq),
        chunk_size, on_chunk)
    if on_progress:
        on_progress(result)

    # 2) faces (ref detection_frames via frame_id AND videos) -> before frames.
    result.faces = _delete_chunked(session, Face, _scope_faces(), chunk_size,
                                   on_chunk)
    if on_progress:
        on_progress(result)

    # 3) rows referencing videos (now safe — faces are gone):
    result.preview_frames = _delete_chunked(
        session, PreviewFrame,
        PreviewFrame.video_id.in_(select(Video.id).where(Video.source_id == source_id)),
        chunk_size, on_chunk)
    if on_progress:
        on_progress(result)
    result.detection_frames = _delete_chunked(
        session, DetectionFrame,
        DetectionFrame.video_id.in_(select(Video.id).where(Video.source_id == source_id)),
        chunk_size, on_chunk)
    if on_progress:
        on_progress(result)
    result.watch_history = _delete_chunked(
        session, WatchHistory,
        WatchHistory.video_id.in_(select(Video.id).where(Video.source_id == source_id)),
        chunk_size, on_chunk)
    if on_progress:
        on_progress(result)
    # job_logs.video_id has no FK, but it is video-scoped data — clean it too.
    result.job_logs = _delete_chunked(
        session, JobLog,
        JobLog.video_id.in_(select(Video.id).where(Video.source_id == source_id)),
        chunk_size, on_chunk)
    if on_progress:
        on_progress(result)

    # 4) videos (now nothing references them).
    result.videos = _delete_chunked(
        session, Video, Video.source_id == source_id, chunk_size, on_chunk)
    if on_progress:
        on_progress(result)

    # 5) identity cleanup — clusters/people the face deletes above may have emptied
    #    (both span sources, so the guards are LIBRARY-WIDE existence checks, never
    #    source-scoped; mirrors the orphan pass in the retired service.purge_source).
    #    A FaceCluster no surviving Face references is a ghost: it would sit in the
    #    review queue ('unreviewed', videos:0) forever. Its person_id FK also blocks
    #    the people delete below, so clusters go first.
    result.face_clusters = _delete_chunked(
        session, FaceCluster,
        ~select(Face.id).where(Face.cluster_id == FaceCluster.id).exists(),
        chunk_size, on_chunk)
    if on_progress:
        on_progress(result)
    #    A Person left with NO faces, NO clusters and NO PersonReference is
    #    unreachable garbage. Unlike the retired purge (which deleted an orphan
    #    person's references along with it), a person that still has a reference
    #    photo is KEPT — PersonReference rows are library-wide reference data this
    #    purge never touches (see the module docstring / HOLDERS).
    result.people = _delete_chunked(
        session, Person,
        (~select(Face.id).where(Face.person_id == Person.id).exists())
        & (~select(FaceCluster.id).where(FaceCluster.person_id == Person.id).exists())
        & (~select(PersonReference.id).where(
            PersonReference.person_id == Person.id).exists()),
        chunk_size, on_chunk)
    if on_progress:
        on_progress(result)
    #    Surviving people may have a cover_face_id pointing at a face this purge
    #    just deleted (the column has no FK) — null it, as the retired purge did,
    #    so the cover doesn't dangle. Committed with the jobs delete below.
    session.execute(
        sa_update(Person).where(
            Person.cover_face_id.is_not(None),
            ~select(Face.id).where(Face.id == Person.cover_face_id).exists(),
        ).values(cover_face_id=None))

    # 6) the source's video-scoped jobs (set-based, not FK-bound). The video id is
    #    inside the JSON payload, so match it with the PostgreSQL JSON probe.
    result.jobs = _delete_source_jobs(session, video_ids)
    session.commit()
    if on_progress:
        on_progress(result)

    # done iff no derived rows remain for the source. (No orphan-sha computation —
    # the deferred GC sweeper reclaims orphans from the on-disk set; see docstring.)
    result.done = not _source_video_ids(session, source_id)
    return result


def _delete_source_jobs(session: Session, video_ids: list[int]) -> int:
    """Delete jobs whose JSON payload's ``video_id`` is one of ``video_ids`` with a
    single set-based statement (replacing the legacy O(all-jobs) Python scan).

    The video id lives inside ``jobs.payload`` (a JSON Text column, no FK), so we
    extract it via :func:`framewise.jobs.sql.payload_int_match`. Returns rows deleted."""
    if not video_ids:
        return 0
    id_list = ", ".join(str(int(v)) for v in video_ids)  # ints, safe to inline
    cond = payload_int_match("video_id", f"IN ({id_list})")
    res = session.execute(
        sa_delete(Job).where(text(cond)))
    return res.rowcount or 0
