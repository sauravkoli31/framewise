"""Deferred, bounded artifact GC sweeper (§P1.6, Task 3).

The set-based purge (:mod:`framewise.sources.purge`) deletes a source's derived
ROWS but deliberately never unlinks a file (no filesystem work in the request/job
txn). This module is the disk-side complement: a periodic, bounded sweep that
reclaims content-addressed artifact files no surviving DB row references anymore.

Safety is the whole point — the incident this redesign closes was data loss from a
per-source, racy purge. The sweeper therefore layers five guards:

  1. **Library-wide orphan-hood.** A file is only a candidate if its sha is
     referenced by NO surviving row in ANY holder table for its kind — computed via
     :func:`framewise.sources.purge.orphan_shas` over the ON-DISK set. A sha shared
     with another source's surviving row is never unlinked.
  2. **Grace window.** Only files whose mtime is older than ``grace_hours`` are
     eligible. A rescan that just wrote an artifact but hasn't yet committed the row
     referencing it is protected (its file is young).
  3. **Skip-in-flight.** If ANY source is busy (rebuilding / scanning / deleting) the
     sweep aborts immediately: a re-creating rescan could make a live sha look
     momentarily orphaned. We only sweep on a fully-quiescent library.
  4. **Mass-delete alarm.** If a run would unlink more than ``mass_delete_frac`` of a
     kind's files, it ABORTS and logs a warning instead — a regression/bug guard so a
     logic error can never wipe most of an artifact dir.
  5. **Bounded enumeration + cap.** ONE artifact kind per call (round-robin across
     calls), capped at ``max_unlinks`` files, so a single sweep is O(one kind's dir)
     and never holds the loop for long.

Every run emits one ``job_logs`` summary (``kind="gc_sweep"``) so Activity shows
what was reclaimed (or why it skipped/aborted). The sweeper is wired into the worker
loop on an hourly interval, guarded so it can never kill the loop.
"""
from __future__ import annotations

import os
import time
from itertools import cycle
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from framewise.contracts.paths import ArtifactKind, artifact_path, is_valid_sha
from framewise.jobs.logs import log_event
from framewise.sources.purge import orphan_shas

# Stable round-robin order over the artifact kinds. ``_KIND_CYCLE`` advances by one
# kind per ``sweep_orphan_artifacts`` call so successive calls visit every kind in
# turn — the per-call bound (one kind's dir) without ever starving a kind.
_KINDS: list[ArtifactKind] = list(ArtifactKind)
_KIND_CYCLE = cycle(_KINDS)

# Source statuses that mean "busy" — a sweep is unsafe while any source is in one of
# these (a re-creating rescan could make a live sha look orphaned).
_BUSY_STATUSES = ("scanning", "deleting", "rebuild_purging", "rebuild_rescanning")

# Orphan-query batch size: ``orphan_shas`` binds its candidate set into a SQL
# ``IN (...)``, so the candidate set MUST stay bounded (SQLAlchemy does not auto-chunk
# ``.in_()``; stock legacy database caps bound variables at 999 / 32766). The on-disk sha set
# can be tens of thousands of files, so we chunk it and union the orphan results per
# batch. 500 is comfortably under the conservative 999 limit.
_ORPHAN_BATCH = 500

# Below this many on-disk files the mass-delete fraction guard is skipped: on a tiny
# library a couple of genuine orphans can trivially exceed any fraction, which would
# wrongly abort and never reclaim. The guard exists to catch a logic regression that
# marks a LARGE dir orphaned; under this floor that risk is immaterial.
_MASS_DELETE_FLOOR = 20


def _any_source_busy(session: Session) -> bool:
    """True iff ANY source is mid-op (scan/delete/rebuild). The sweep is only safe on
    a fully-quiescent library, so this is a hard skip — not a per-source filter."""
    placeholders = ",".join(f":s{i}" for i in range(len(_BUSY_STATUSES)))
    params = {f"s{i}": v for i, v in enumerate(_BUSY_STATUSES)}
    row = session.execute(
        text(f"SELECT 1 FROM sources WHERE status IN ({placeholders}) LIMIT 1"),
        params).first()
    return row is not None


def reclaim_artifact_candidates(
    session: Session,
    data_dir,
    candidates: dict[ArtifactKind, set[str]],
    *,
    batch_size: int = _ORPHAN_BATCH,
) -> dict:
    """Immediately reclaim artifacts explicitly derived from a deleted source.

    Unlike the periodic whole-directory sweep, this path needs neither a grace
    window nor a mass-delete alarm: every candidate was snapshotted from the
    source immediately before its relational purge.  It still checks orphan-hood
    library-wide in bounded batches, so shared content survives.

    A SHARE lock freezes source operation states and artifact holder tables while
    references are checked and files are unlinked.  If another source was already
    busy, cleanup is deferred to the periodic sweeper instead of racing its
    uncommitted artifact writes.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    if not candidates:
        return {"unlinked": 0, "by_kind": {}}

    session.execute(text(
        "LOCK TABLE sources, videos, preview_frames, detection_frames, faces, "
        "face_clusters, person_references IN SHARE MODE"
    ))
    if _any_source_busy(session):
        return {"unlinked": 0, "by_kind": {}, "skipped": "source_busy"}

    data_dir = Path(data_dir)
    by_kind: dict[str, int] = {}
    total = 0
    failed = 0
    for kind, kind_candidates in candidates.items():
        shas = list(kind_candidates)
        unlinked = 0
        for i in range(0, len(shas), batch_size):
            orphans = orphan_shas(session, kind, set(shas[i:i + batch_size]))
            for sha in orphans:
                try:
                    artifact_path(data_dir, kind, sha).unlink()
                    unlinked += 1
                except FileNotFoundError:
                    pass
                except (OSError, ValueError):
                    failed += 1
        if unlinked:
            by_kind[kind.value] = unlinked
            total += unlinked
    return {"unlinked": total, "by_kind": by_kind, "failed": failed}


def _disk_shas(kind_dir: Path, kind: ArtifactKind, data_dir: Path) -> list[str]:
    """The valid artifact shas present on disk in ``kind_dir``.

    The expected filename suffix is derived from ``artifact_path`` (via a sentinel
    sha) so the extension is never hardcoded here — a future change to
    ``artifact_path``'s scheme propagates automatically.

    Filters to ``is_valid_sha`` so a stray temp file / non-artifact never enters the
    orphan computation (and the sha-validating ``artifact_path`` never raises on it)."""
    if not kind_dir.is_dir():
        return []
    # Derive the extension from artifact_path using a synthetic valid sha so we
    # never hardcode ".jpg" here.  The sentinel sha is 64 zeros — always valid.
    _SENTINEL_SHA = "0" * 64
    _artifact_suffix = artifact_path(data_dir, kind, _SENTINEL_SHA).suffix  # e.g. ".jpg"
    shas: list[str] = []
    for entry in os.scandir(kind_dir):
        if not entry.is_file():
            continue
        name = entry.name
        if not name.endswith(_artifact_suffix):
            continue
        sha = name[:-len(_artifact_suffix)]
        if is_valid_sha(sha):
            shas.append(sha)
    return shas


def sweep_orphan_artifacts(
    session: Session,
    data_dir,
    *,
    max_unlinks: int = 2000,
    grace_hours: int = 24,
    now: float | None = None,
    mass_delete_frac: float = 0.2,
) -> dict:
    """Reclaim orphaned artifact files for ONE artifact kind (round-robin per call).

    Returns a summary dict (``kind``, ``unlinked``, ``examined``, and one of
    ``skipped`` / ``aborted`` when the run bailed). Emits a ``gc_sweep`` ``job_logs``
    row with the same counts. NEVER unlinks a still-referenced sha; only unlinks files
    older than ``grace_hours``; skips entirely while any source is busy; aborts + warns
    if a run would unlink > ``mass_delete_frac`` of the kind's files; caps at
    ``max_unlinks``. See the module docstring for the full safety contract.

    Each call processes exactly one kind (the shared round-robin cursor advances by
    one) so a single sweep is bounded to O(one kind's dir); successive calls visit
    every kind in turn.
    """
    data_dir = Path(data_dir)
    conn = session.connection()

    # Guard 3: skip the ENTIRE sweep while any source is mid-op. A busy library can
    # have a live sha that momentarily looks orphaned (a rescan deleted the old row
    # but hasn't committed the new one). Log it so the skip is observable.
    if _any_source_busy(session):
        summary = {"kind": None, "unlinked": 0, "examined": 0,
                   "skipped": "source_busy"}
        log_event(conn, "gc_sweep", "skipped: a source is busy (in-flight op)",
                  level="info")
        return summary

    # Round-robin: one kind this call (bounded enumeration), advancing the cursor.
    kind = next(_KIND_CYCLE)

    now = time.time() if now is None else now
    grace_cutoff = now - grace_hours * 3600
    kind_dir = data_dir / kind.value

    on_disk = _disk_shas(kind_dir, kind, data_dir)
    examined = len(on_disk)
    if examined == 0:
        summary = {"kind": kind.value, "unlinked": 0, "examined": 0}
        log_event(conn, "gc_sweep",
                  f"{kind.value}: no files on disk", level="info")
        return summary

    # Guard 1: orphan-hood is library-wide over the ON-DISK candidate set. Anything
    # still referenced by any surviving row in any holder is excluded here. The
    # on-disk set may be tens of thousands of shas, so we CHUNK it: orphan_shas binds
    # its candidate set into one SQL IN (...) and requires a bounded set (SQLAlchemy
    # does not auto-chunk .in_(); legacy database caps bound variables). We call orphan_shas
    # per batch and union the results — a sha referenced by a surviving row in ANY
    # batch is excluded from every batch's orphans (orphan-hood is computed against
    # the whole DB each call), so a cross-batch referenced sha is never returned.
    orphans: set[str] = set()
    for i in range(0, examined, _ORPHAN_BATCH):
        batch = set(on_disk[i:i + _ORPHAN_BATCH])
        orphans |= orphan_shas(session, kind, batch)

    # Guard 2: only unlink files older than the grace window. A young orphan may be a
    # rescan's freshly-written file whose row isn't committed yet — keep it.
    eligible: list[Path] = []
    for sha in orphans:
        path = artifact_path(data_dir, kind, sha)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue  # vanished between scandir and stat — nothing to unlink.
        if mtime < grace_cutoff:
            eligible.append(path)

    # Guard 4: mass-delete alarm. If unlinking the eligible set would remove more than
    # mass_delete_frac of the kind's files, abort + warn (a logic regression could
    # mark most of a dir orphaned; refuse to act on it). Skipped below a small
    # absolute floor: on a tiny library a couple of genuine orphans trivially exceed
    # any fraction, which would wrongly abort and never reclaim. The guard targets a
    # regression that orphans a LARGE dir, so under the floor the fraction is moot.
    if (examined >= _MASS_DELETE_FLOOR and eligible
            and len(eligible) > mass_delete_frac * examined):
        summary = {"kind": kind.value, "unlinked": 0, "examined": examined,
                   "aborted": "mass_delete_guard", "eligible": len(eligible)}
        log_event(conn, "gc_sweep",
                  f"{kind.value}: ABORTED mass-delete guard — {len(eligible)}/"
                  f"{examined} files ({len(eligible) / examined:.0%}) exceed the "
                  f"{mass_delete_frac:.0%} threshold; unlinked nothing",
                  level="warning")
        return summary

    # Guard 3 (re-assert): close the busy-check TOCTOU. The initial _any_source_busy
    # check ran before the (potentially slow) orphan compute + grace stat; a source
    # could have claimed SCANNING/REBUILD since then and re-referenced one of these
    # shas. Re-assert quiescence with the cheap indexed query IMMEDIATELY before the
    # unlink loop; if busy now, abort without unlinking anything.
    if eligible and _any_source_busy(session):
        summary = {"kind": kind.value, "unlinked": 0, "examined": examined,
                   "aborted": "source_busy", "eligible": len(eligible)}
        log_event(conn, "gc_sweep",
                  f"{kind.value}: ABORTED — a source turned busy after the orphan "
                  f"compute; unlinked nothing", level="info")
        return summary

    # Guard 5: cap. Unlink at most max_unlinks; the rest are reclaimed next run.
    unlinked = 0
    for path in eligible:
        if unlinked >= max_unlinks:
            break
        try:
            path.unlink()
            unlinked += 1
        except FileNotFoundError:
            pass  # already gone — count it as nothing, fine.
        except OSError:
            pass  # permission / transient — skip; next run retries.

    summary = {"kind": kind.value, "unlinked": unlinked, "examined": examined,
               "eligible": len(eligible)}
    log_event(conn, "gc_sweep",
              f"{kind.value}: unlinked {unlinked} orphan(s) of {len(eligible)} "
              f"eligible / {examined} on disk", level="info")
    return summary
