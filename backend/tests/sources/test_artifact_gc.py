"""Deferred, bounded artifact GC sweeper (§P1.6, Task 3).

``sweep_orphan_artifacts(session, data_dir, *, max_unlinks=2000, ...)`` reclaims
content-addressed artifact files that no surviving DB row references anymore. It
is the disk-side complement to the set-based purge (which deletes rows but never
unlinks). Safety contract:

  * NEVER unlinks a still-referenced (library-wide) sha — orphan-hood is computed
    via :func:`framewise.sources.purge.orphan_shas` over the ON-DISK set.
  * Only unlinks files older than ``grace_hours`` (a freshly-written artifact a
    rescan just created and hasn't yet committed its row for is protected).
  * Skips entirely while ANY source is busy (rebuilding/scanning/deleting) — a
    re-creating rescan could make a live sha momentarily look orphaned.
  * Mass-delete guard: aborts + warns if a run would unlink > ``mass_delete_frac``
    of the kind's files (a bug/regression alarm).
  * Bounded: one kind per call (round-robin), capped at ``max_unlinks``.
"""
import os
import time

import framewise.sources.artifact_gc as gc
from sqlalchemy import text

from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import (
    Base, Source, Video, DetectionFrame, Face,
)
from framewise.db.session import make_engine, make_session_factory
from framewise.media.artifacts import save_image_bytes
from framewise.sources.artifact_gc import sweep_orphan_artifacts


def _session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _write_crop(data_dir, byte: int) -> str:
    """Write a unique crop artifact (content-addressed) and return its sha."""
    return save_image_bytes(data_dir, ArtifactKind.CROP, bytes([byte]) * 32)


def _write_crop_bytes(data_dir, payload: bytes) -> str:
    """Write a crop artifact from arbitrary bytes (content-addressed) -> its sha.
    Lets a test mint far more than 256 distinct shas (vs the single-byte helper)."""
    return save_image_bytes(data_dir, ArtifactKind.CROP, payload)


def _sweep_crop(session, data_dir, **kw) -> dict:
    """Drive the round-robin cursor until it lands on the CROP kind and return that
    run's summary. The sweep visits one kind per call; the behavior tests below only
    seed CROP files (every other kind's dir is empty -> a no-op pass), so advancing to
    CROP is deterministic and side-effect-free for the other kinds. A run that bails
    early (source_busy) returns immediately regardless of kind."""
    for _ in range(len(ArtifactKind) + 1):
        r = sweep_orphan_artifacts(session, data_dir, **kw)
        if r.get("skipped") or r.get("kind") == ArtifactKind.CROP.value:
            return r
    raise AssertionError("round-robin never reached the CROP kind")


def _age_file(path, seconds_old: float) -> None:
    """Backdate a file's mtime so it reads as ``seconds_old`` seconds old."""
    past = time.time() - seconds_old
    os.utime(path, (past, past))


def _seed_source_with_face(s, crop_sha: str, *, status: str = "idle") -> int:
    src = Source(label="A", root_path="/a", status=status)
    s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a/v", content_hash=f"h{crop_sha[:6]}",
              filename="a.mp4")
    s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="d" * 64)
    s.add(fr); s.flush()
    s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0],
               det_score=0.9, crop_sha=crop_sha, quality_flags=0, aligned=True))
    s.flush()
    return src.id


def test_orphan_older_than_grace_unlinked(tmp_path):
    data_dir = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        # Several referenced shas (surviving Faces keep them) so the single orphan
        # stays well under the 20% mass-delete threshold, + one orphan sha (no row).
        ref_shas = [_write_crop(data_dir, b) for b in (1, 3, 4, 5, 6)]
        orphan_sha = _write_crop(data_dir, 2)
        for sha in ref_shas:
            _seed_source_with_face(s, sha)
        s.commit()

    ref_paths = [artifact_path(data_dir, ArtifactKind.CROP, sha) for sha in ref_shas]
    orphan_path = artifact_path(data_dir, ArtifactKind.CROP, orphan_sha)
    # All old enough to be eligible by mtime.
    for p in [*ref_paths, orphan_path]:
        _age_file(p, 48 * 3600)

    with Session() as s:
        result = _sweep_crop(s, data_dir, grace_hours=24)

    assert not orphan_path.exists(), "orphan crop should be unlinked"
    assert all(p.exists() for p in ref_paths), \
        "referenced crops must be kept (data-loss guard)"
    assert result["kind"] == ArtifactKind.CROP.value
    assert result["unlinked"] == 1


def test_younger_than_grace_kept(tmp_path):
    data_dir = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        _seed_source_with_face(s, _write_crop(data_dir, 1))  # keep a referenced file
        orphan_sha = _write_crop(data_dir, 2)
        s.commit()

    orphan_path = artifact_path(data_dir, ArtifactKind.CROP, orphan_sha)
    # Freshly written (default mtime ~ now) — within the grace window.
    with Session() as s:
        result = _sweep_crop(s, data_dir, grace_hours=24)

    assert orphan_path.exists(), "young orphan must be kept (rescan-in-flight guard)"
    assert result["unlinked"] == 0


def test_skips_when_source_rebuilding(tmp_path):
    data_dir = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        ref_sha = _write_crop(data_dir, 1)
        orphan_sha = _write_crop(data_dir, 2)
        # The source is mid-rebuild: a re-creating rescan could make a live sha
        # momentarily look orphaned, so the sweep must skip entirely.
        _seed_source_with_face(s, ref_sha, status="rebuild_purging")
        s.commit()

    orphan_path = artifact_path(data_dir, ArtifactKind.CROP, orphan_sha)
    _age_file(orphan_path, 48 * 3600)

    with Session() as s:
        result = sweep_orphan_artifacts(s, data_dir, grace_hours=24)

    assert orphan_path.exists(), "must not unlink while a source is rebuilding"
    assert result["skipped"] == "source_busy"
    assert result["unlinked"] == 0


def test_skips_when_source_scanning(tmp_path):
    data_dir = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        orphan_sha = _write_crop(data_dir, 2)
        _seed_source_with_face(s, _write_crop(data_dir, 1), status="scanning")
        s.commit()
    orphan_path = artifact_path(data_dir, ArtifactKind.CROP, orphan_sha)
    _age_file(orphan_path, 48 * 3600)
    with Session() as s:
        result = sweep_orphan_artifacts(s, data_dir, grace_hours=24)
    assert orphan_path.exists()
    assert result["skipped"] == "source_busy"


def test_mass_delete_guard_aborts_and_warns(tmp_path):
    data_dir = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        # 5 referenced + 20 orphans => 25 examined (over the small-library floor),
        # 80% orphaned — well over the 20% default fraction.
        ref_shas = [_write_crop(data_dir, b) for b in (1, 6, 7, 8, 9)]
        orphans = [_write_crop_bytes(data_dir, f"mass-{i}".encode()) for i in range(20)]
        for sha in ref_shas:
            _seed_source_with_face(s, sha)
        s.commit()

    for sha in [*orphans, *ref_shas]:
        _age_file(artifact_path(data_dir, ArtifactKind.CROP, sha), 48 * 3600)

    with Session() as s:
        result = _sweep_crop(s, data_dir, grace_hours=24, mass_delete_frac=0.2)

    # Nothing unlinked; a warning emitted (the bug-guard).
    for sha in orphans:
        assert artifact_path(data_dir, ArtifactKind.CROP, sha).exists()
    assert result["aborted"] == "mass_delete_guard"
    assert result["unlinked"] == 0
    # A warning-level gc_sweep log was written.
    with Session() as s:
        warns = s.execute(text(
            "SELECT count(*) FROM job_logs WHERE kind='gc_sweep' AND level='warning'"
        )).scalar()
    assert warns >= 1


def test_mass_delete_guard_skipped_below_floor_tiny_library(tmp_path):
    """FIX 3c: below the small-library floor the fraction guard is skipped so a tiny
    library still reclaims. 1 referenced + 1 orphan (2 examined, 50% > 20%) would
    over-fire the guard and never reclaim; with the floor the orphan is unlinked."""
    data_dir = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        ref_sha = _write_crop(data_dir, 1)
        orphan_sha = _write_crop(data_dir, 2)
        _seed_source_with_face(s, ref_sha)
        s.commit()
    orphan_path = artifact_path(data_dir, ArtifactKind.CROP, orphan_sha)
    _age_file(orphan_path, 48 * 3600)
    _age_file(artifact_path(data_dir, ArtifactKind.CROP, ref_sha), 48 * 3600)

    with Session() as s:
        result = _sweep_crop(s, data_dir, grace_hours=24, mass_delete_frac=0.2)

    assert not orphan_path.exists(), "tiny-library orphan should still be reclaimed"
    assert artifact_path(data_dir, ArtifactKind.CROP, ref_sha).exists()
    assert result["unlinked"] == 1
    assert "aborted" not in result


def test_cap_respected(tmp_path):
    data_dir = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        # Many referenced files so the orphans are a small fraction (mass-delete
        # guard won't trip), but more orphans than the cap.
        for b in range(10, 30):
            _seed_source_with_face(s, _write_crop(data_dir, b))
        orphans = [_write_crop(data_dir, b) for b in (2, 3, 4)]
        s.commit()
    for sha in orphans:
        _age_file(artifact_path(data_dir, ArtifactKind.CROP, sha), 48 * 3600)

    with Session() as s:
        result = _sweep_crop(s, data_dir, grace_hours=24, max_unlinks=2)

    assert result["unlinked"] == 2
    surviving = [sha for sha in orphans
                 if artifact_path(data_dir, ArtifactKind.CROP, sha).exists()]
    assert len(surviving) == 1, "the cap must leave one orphan for the next run"


def test_orphan_query_chunked_over_large_candidate_set(tmp_path):
    """FIX 1: a kind dir with more on-disk shas than one orphan-query batch must be
    swept by CHUNKING the candidate set into per-batch orphan_shas calls (never one
    giant IN-bind that overflows legacy database's variable limit). The referenced sha (kept
    alive by a surviving Face row) is NEVER returned/unlinked even though it lives in
    a *different* batch from most orphans, and orphans across batches ARE reclaimed.
    """
    data_dir = tmp_path / "data"
    Session = _session(tmp_path)

    # 1200 on-disk crop shas — larger than one 500-sha batch (3 batches). One is
    # referenced by a surviving Face; the rest are orphans. The referenced sha is
    # deliberately placed near the END so it falls in a later batch than most.
    n = 1200
    shas = [_write_crop_bytes(data_dir, f"crop-{i:05d}".encode()) for i in range(n)]
    ref_sha = shas[1100]
    with Session() as s:
        _seed_source_with_face(s, ref_sha)
        s.commit()

    # Age every file past the grace window so mtime never gates eligibility here.
    for sha in shas:
        _age_file(artifact_path(data_dir, ArtifactKind.CROP, sha), 48 * 3600)

    # Count orphan_shas invocations + assert each batch is bounded (<= 500), i.e. the
    # query is issued per-BATCH, not per-sha and not once over the whole set.
    real_orphan_shas = gc.orphan_shas
    calls: list[int] = []

    def _counting_orphan_shas(session, kind, candidate_shas):
        calls.append(len(candidate_shas))
        return real_orphan_shas(session, kind, candidate_shas)

    gc.orphan_shas = _counting_orphan_shas
    try:
        with Session() as s:
            result = _sweep_crop(s, data_dir, grace_hours=24,
                                 max_unlinks=10_000, mass_delete_frac=1.0)
    finally:
        gc.orphan_shas = real_orphan_shas

    # Issued per-batch: more than one call, every batch bounded, batches cover all.
    assert len(calls) > 1, "must chunk the candidate set into >1 batch"
    assert max(calls) <= 500, "each orphan query batch must stay bounded (<=500)"
    assert sum(calls) == n, "every on-disk sha must be examined exactly once"

    # The referenced sha is never unlinked; all 1199 orphans are reclaimed.
    assert artifact_path(data_dir, ArtifactKind.CROP, ref_sha).exists(), \
        "a referenced sha must NEVER be unlinked, even from a later batch"
    assert result["unlinked"] == n - 1, "orphans across all batches must be reclaimed"
    surviving = sum(1 for sha in shas
                    if artifact_path(data_dir, ArtifactKind.CROP, sha).exists())
    assert surviving == 1, "only the referenced crop should survive"


def test_aborts_if_source_becomes_busy_before_unlink(tmp_path):
    """FIX 2 (TOCTOU): the busy check is re-asserted immediately before the unlink
    loop. If a source claims a busy status AFTER the initial check but BEFORE unlink,
    the sweep aborts without unlinking (it could re-reference a sha mid-sweep)."""
    data_dir = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        # Several referenced + one orphan so the mass-delete guard never pre-empts
        # the busy re-assert (the orphan is a small fraction of the dir).
        ref_shas = [_write_crop(data_dir, b) for b in (1, 3, 4, 5, 6)]
        orphan_sha = _write_crop(data_dir, 2)
        src_id = None
        for sha in ref_shas:
            src_id = _seed_source_with_face(s, sha, status="idle")
        s.commit()
    orphan_path = artifact_path(data_dir, ArtifactKind.CROP, orphan_sha)
    for sha in [*ref_shas, orphan_sha]:
        _age_file(artifact_path(data_dir, ArtifactKind.CROP, sha), 48 * 3600)

    # Flip the source to a busy status mid-sweep: patch orphan_shas (called AFTER the
    # initial busy check, BEFORE the unlink loop) to seed the busy status. The
    # re-assert just before unlink must then observe it and abort.
    real_orphan_shas = gc.orphan_shas

    def _busy_then_compute(session, kind, candidate_shas):
        session.execute(
            text("UPDATE sources SET status='scanning' WHERE id=:i"), {"i": src_id})
        session.flush()
        return real_orphan_shas(session, kind, candidate_shas)

    gc.orphan_shas = _busy_then_compute
    try:
        with Session() as s:
            result = _sweep_crop(s, data_dir, grace_hours=24)
    finally:
        gc.orphan_shas = real_orphan_shas

    assert orphan_path.exists(), "must not unlink once a source turned busy mid-sweep"
    assert result["unlinked"] == 0
    assert result.get("aborted") == "source_busy"


def test_round_robin_kind_selection(tmp_path):
    data_dir = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        s.add(Source(label="A", root_path="/a", status="idle"))
        s.commit()

    # Each call processes exactly ONE kind; over successive calls the cursor
    # advances through every kind (bounded enumeration per call).
    seen = []
    with Session() as s:
        for _ in range(len(ArtifactKind) + 1):
            r = sweep_orphan_artifacts(s, data_dir, grace_hours=24)
            seen.append(r["kind"])
    distinct = set(seen)
    assert distinct == {k.value for k in ArtifactKind}, (
        "round-robin must visit every artifact kind across calls"
    )
