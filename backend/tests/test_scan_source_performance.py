import os
from datetime import datetime, timezone

from sqlalchemy import event

from framewise.db.models import Base, Source, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.media import handlers
from framewise.sources.walk import DiscoveredVideo, WalkErrors


def _database(tmp_path):
    engine = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(engine)
    return engine, make_session_factory(engine)


def test_scan_reuses_discovered_metadata_instead_of_restating_file(tmp_path, monkeypatch):
    engine, Session = _database(tmp_path)
    root = tmp_path / "media"
    root.mkdir()
    real_path = root / "cached.mp4"
    real_path.write_bytes(b"cached metadata")
    cached_stat = real_path.stat()

    class NoStatPath:
        name = real_path.name

        def __str__(self):
            return str(real_path)

        def stat(self):
            raise AssertionError("scan repeated metadata request")

    def discovered(_root, errors, *, workers):
        assert workers == 8
        assert errors == []
        yield DiscoveredVideo(NoStatPath(), cached_stat)

    monkeypatch.setattr(handlers, "discover_video_entries", discovered)
    with Session() as session:
        source = Source(label="cached", root_path=str(root))
        session.add(source)
        session.flush()
        assert handlers._scan_body(session, source.id) == 1


def test_rescan_prefetches_existing_videos_in_one_query(tmp_path):
    engine, Session = _database(tmp_path)
    root = tmp_path / "media"
    root.mkdir()
    paths = [root / "one.mp4", root / "two.mkv"]
    for path in paths:
        path.write_bytes(b"existing")

    with Session() as session:
        source = Source(label="prefetch", root_path=str(root))
        session.add(source)
        session.flush()
        source_id = source.id
        for path in paths:
            stat_result = path.stat()
            session.add(Video(
                source_id=source_id,
                abs_path=str(path),
                filename=path.name,
                content_hash="aabbccddeeff0011",
                status="ready",
                size=stat_result.st_size,
                fs_modified=datetime.fromtimestamp(stat_result.st_mtime, tz=timezone.utc),
            ))
        session.commit()

    video_selects = 0

    def count_video_selects(_conn, _cursor, statement, _parameters, _context, _many):
        nonlocal video_selects
        normalized = " ".join(statement.lower().split())
        if normalized.startswith("select") and "from videos" in normalized:
            video_selects += 1

    event.listen(engine, "before_cursor_execute", count_video_selects)
    try:
        with Session() as session:
            assert handlers._scan_body(session, source_id) == 2
    finally:
        event.remove(engine, "before_cursor_execute", count_video_selects)

    assert video_selects == 1


def test_scan_wrapper_preserves_bounded_error_totals(monkeypatch):
    def fake_scan_body(_session, _source_id):
        errors = WalkErrors(max_items=1)
        errors.record("first")
        errors.record("second")
        handlers._scan_body._walk_errors = errors
        return 0

    monkeypatch.setattr(handlers, "_scan_body", fake_scan_body)

    count, errors = handlers._run_scan_body(
        object(), 1, conn=object(), job_id=9,
    )

    assert count == 0
    assert errors == ["first"]
    assert errors.total == 2
    assert errors.dropped == 1
