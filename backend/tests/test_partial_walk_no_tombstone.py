"""A PARTIAL walk (unreadable subdirectory mid-scan) must not tombstone.

discover_videos skips unreadable dirs/entries and keeps going, so a transient
SMB hiccup on ONE subdirectory still yields files (found_any=True) and Guard 2
never trips — yet every video under the unlistable subtree is absent from
`seen` and would be marked deleted. The scan must upsert what it found but skip
tombstone_missing when the walk reported any errors.
"""
import os

from sqlalchemy import func, select

from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, JobLog, Source, Video
from framewise.contracts.enums import JobType
from framewise.jobs import queue as q
from framewise.sources.walk import DiscoveredVideo, discover_videos
from framewise.worker.loop import run_once

import framewise.media.handlers as H


def _setup(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


# ── walk: errors list records skipped dirs ───────────────────────────────────

def test_walk_records_unreadable_subdir(tmp_path):
    bad = tmp_path / "no_access"
    bad.mkdir()
    (bad / "hidden.mp4").write_bytes(b"x")
    (tmp_path / "good.mp4").write_bytes(b"x")
    os.chmod(bad, 0o000)
    try:
        errors: list[str] = []
        found = sorted(p.name for p in discover_videos(tmp_path, errors=errors))
        assert "good.mp4" in found
        # Root can read anything, so the error path is untestable there.
        if os.getuid() != 0:
            assert errors, "unreadable subdir must be recorded in errors"
            assert str(bad) in errors[0]
    finally:
        os.chmod(bad, 0o755)  # restore so tmp_path cleanup works


def test_walk_clean_scan_records_no_errors(tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"x")
    errors: list[str] = []
    assert [p.name for p in discover_videos(tmp_path, errors=errors)] == ["a.mp4"]
    assert errors == []


# ── scan: walk errors -> upserts kept, tombstone skipped ─────────────────────

def _seed(tmp_path, Session):
    """Source with one live file on disk + one DB video that the walk will NOT
    yield (as if it lives under the unlistable subtree). Returns ids + path."""
    srcdir = tmp_path / "media"
    srcdir.mkdir()
    good = srcdir / "good.mp4"
    good.write_bytes(b"\x00" * 64)
    with Session() as s:
        src = Source(label="flaky", root_path=str(srcdir))
        s.add(src); s.flush()
        src_id = src.id
        hidden = Video(source_id=src_id,
                       abs_path=str(srcdir / "flaky_subdir" / "hidden.mp4"),
                       content_hash="aabbcc", filename="hidden.mp4",
                       status="ready")
        s.add(hidden); s.flush()
        hidden_id = hidden.id
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src_id})
        s.commit()
    return src_id, hidden_id, good


def test_partial_walk_skips_tombstone(tmp_path, monkeypatch):
    eng, Session = _setup(tmp_path)
    src_id, hidden_id, good = _seed(tmp_path, Session)

    def fake_discover(root, errors=None, *, workers):
        # One subtree failed to enumerate; the rest of the walk succeeded.
        if errors is not None:
            errors.record(f"{root}/flaky_subdir: [Errno 5] Input/output error")
        yield DiscoveredVideo(good, good.stat())

    monkeypatch.setattr(H, "discover_video_entries", fake_discover)
    with eng.connect() as conn:
        run_once(conn, "w-test")

    with Session() as s:
        hidden = s.get(Video, hidden_id)
        assert hidden.deleted is False, (
            "video under the unlistable subtree must NOT be tombstoned")
        # the found file was still upserted
        assert s.scalar(select(func.count(Video.id)).where(
            Video.abs_path == str(good), Video.deleted == False)) == 1  # noqa: E712
        # the scan itself succeeded (partial walk is a warning, not a failure)
        assert s.get(Source, src_id).status == "idle"
        # ...and the skip was surfaced in the activity log
        warned = s.scalar(select(func.count(JobLog.id)).where(
            JobLog.level == "warning",
            JobLog.message.like("%skipping tombstone%")))
        assert warned == 1


def test_clean_walk_still_tombstones_missing(tmp_path, monkeypatch):
    """Control: with NO walk errors the existing tombstone semantics hold."""
    eng, Session = _setup(tmp_path)
    src_id, hidden_id, good = _seed(tmp_path, Session)

    def fake_discover(root, errors=None, *, workers):
        yield DiscoveredVideo(good, good.stat())

    monkeypatch.setattr(H, "discover_video_entries", fake_discover)
    with eng.connect() as conn:
        run_once(conn, "w-test")

    with Session() as s:
        assert s.get(Video, hidden_id).deleted is True, (
            "a genuinely missing video must still be tombstoned on a clean walk")
        assert s.get(Source, src_id).status == "idle"
