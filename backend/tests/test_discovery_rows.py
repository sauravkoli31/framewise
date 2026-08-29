import os
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, WatchHistory
from framewise.discovery.rows import recently_added, unwatched, same_folder, with_same_people


def _setup(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _video(s, src, name, status="ready"):
    v = Video(source_id=src.id, abs_path=f"/x/{name}", content_hash=name, filename=name, status=status)
    s.add(v); s.flush(); return v


def test_recently_added_orders_and_filters(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="m", root_path="/x"); s.add(src); s.flush()
        a = _video(s, src, "a.mp4"); b = _video(s, src, "b.mp4")
        c = _video(s, src, "c.mp4", status="failed")   # excluded (not ready)
        d = _video(s, src, "d.mp4"); d.deleted = True   # excluded (tombstoned)
        s.commit()
        ids = [v.id for v in recently_added(s, limit=10)]
        assert c.id not in ids and d.id not in ids
        assert set(ids) == {a.id, b.id}


def test_unwatched_excludes_completed(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="m", root_path="/x"); s.add(src); s.flush()
        a = _video(s, src, "a.mp4"); b = _video(s, src, "b.mp4")
        s.add(WatchHistory(video_id=a.id, position_s=5, completed=True)); s.commit()
        ids = [v.id for v in unwatched(s, limit=10)]
        assert a.id not in ids and b.id in ids


def test_same_folder_and_same_people(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        s1 = Source(label="s1", root_path="/x"); s2 = Source(label="s2", root_path="/y")
        s.add_all([s1, s2]); s.flush()
        a = _video(s, s1, "a.mp4"); b = _video(s, s1, "b.mp4"); c = _video(s, s2, "c.mp4")
        fr = DetectionFrame(video_id=a.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        p = Person(name="Mom"); s.add(p); s.flush()
        s.add(Face(video_id=a.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha="0"*64, quality_flags=0, aligned=True, person_id=p.id))
        fr2 = DetectionFrame(video_id=c.id, ts_seconds=1, image_sha="y"*64); s.add(fr2); s.flush()
        s.add(Face(video_id=c.id, frame_id=fr2.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha="1"*64, quality_flags=0, aligned=True, person_id=p.id))
        s.commit()
        assert [v.id for v in same_folder(s, a.id)] == [b.id]            # same source, not self
        assert c.id in [v.id for v in with_same_people(s, a.id)]         # shares Mom
        assert b.id not in [v.id for v in with_same_people(s, a.id)]     # no shared person


# --- review-driven coverage (ordering, ranking, on_this_day, ignored, in-progress) ---
from datetime import datetime, timezone, timedelta
from framewise.discovery.rows import on_this_day


def test_recently_added_orders_desc(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="m", root_path="/x"); s.add(src); s.flush()
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        a = _video(s, src, "a.mp4"); a.added_at = base
        b = _video(s, src, "b.mp4"); b.added_at = base + timedelta(days=1)
        s.commit()
        assert [v.id for v in recently_added(s)] == [b.id, a.id]   # newest first


def test_unwatched_includes_in_progress(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="m", root_path="/x"); s.add(src); s.flush()
        a = _video(s, src, "a.mp4")
        s.add(WatchHistory(video_id=a.id, position_s=5, completed=False)); s.commit()
        assert a.id in [v.id for v in unwatched(s)]   # started-but-not-finished still surfaces


def test_on_this_day_matches_monthday_excludes_others_and_null(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="m", root_path="/x"); s.add(src); s.flush()
        today = datetime(2026, 6, 6, 12, 0, tzinfo=timezone.utc)
        hit = _video(s, src, "hit.mp4"); hit.fs_created = datetime(2020, 6, 6, 8, 0, tzinfo=timezone.utc)
        miss = _video(s, src, "miss.mp4"); miss.fs_created = datetime(2020, 6, 7, 8, 0, tzinfo=timezone.utc)
        nul = _video(s, src, "null.mp4")  # fs_created stays None
        s.commit()
        ids = [v.id for v in on_this_day(s, today=today)]
        assert hit.id in ids                       # same month-day, prior year
        assert miss.id not in ids and nul.id not in ids


def test_on_this_day_stmt_compiles_on_both_dialects():
    """Postgres has no strftime — the statement must swap in to_char there
    (a verbatim strftime hard-500s the whole home feed under Postgres)."""
    from sqlalchemy.dialects import postgresql, sqlite
    from framewise.discovery.rows import _on_this_day_stmt
    d = datetime(2026, 6, 6, tzinfo=timezone.utc)
    pg_sql = str(_on_this_day_stmt("postgresql", d, 24).compile(dialect=postgresql.dialect()))
    assert "strftime" not in pg_sql
    assert "to_char" in pg_sql
    lite_sql = str(_on_this_day_stmt("sqlite", d, 24).compile(dialect=sqlite.dialect()))
    assert "strftime" in lite_sql


def test_feed_includes_on_this_day_row(tmp_path):
    """End-to-end on SQLite: a video whose fs_created shares today's month-day
    still surfaces in the assembled home feed's on_this_day row."""
    from framewise.discovery.rows import feed
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="m", root_path="/x"); s.add(src); s.flush()
        now = datetime.now(timezone.utc)
        hit = _video(s, src, "hit.mp4")
        # same month-day, prior year (-4 keeps a Feb-29 run leap-aligned)
        hit.fs_created = now.replace(year=now.year - 4)
        s.commit()
        rows = {r["key"]: [v.id for v in r["videos"]] for r in feed(s)}
        assert hit.id in rows["on_this_day"]


def test_with_same_people_ranks_by_shared_count(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="m", root_path="/x"); s.add(src); s.flush()
        anchor = _video(s, src, "anchor.mp4"); more = _video(s, src, "more.mp4"); less = _video(s, src, "less.mp4")
        p1 = Person(name="P1"); p2 = Person(name="P2"); s.add_all([p1, p2]); s.flush()
        fr = DetectionFrame(video_id=anchor.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        def face(vid, pid, idx):
            return Face(video_id=vid, frame_id=fr.id, det_index=idx, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                        crop_sha=f"{idx:064d}", quality_flags=0, aligned=True, person_id=pid)
        s.add_all([face(anchor.id, p1.id, 1), face(anchor.id, p2.id, 2),
                   face(more.id, p1.id, 3), face(more.id, p2.id, 4),   # shares 2
                   face(less.id, p1.id, 5)])                            # shares 1
        s.commit()
        assert [v.id for v in with_same_people(s, anchor.id)] == [more.id, less.id]  # 2-shared ranked first


def test_with_same_people_excludes_ignored_faces(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="m", root_path="/x"); s.add(src); s.flush()
        anchor = _video(s, src, "a.mp4"); cand = _video(s, src, "c.mp4")
        p = Person(name="P"); s.add(p); s.flush()
        fr = DetectionFrame(video_id=anchor.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        s.add(Face(video_id=anchor.id, frame_id=fr.id, det_index=0, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha="0"*64, quality_flags=0, aligned=True, person_id=p.id))
        s.add(Face(video_id=cand.id, frame_id=fr.id, det_index=1, bbox=[0.0, 0.0, 1.0, 1.0], det_score=0.9,
                   crop_sha="1"*64, quality_flags=0, aligned=True, person_id=p.id, ignored=True))
        s.commit()
        assert cand.id not in [v.id for v in with_same_people(s, anchor.id)]  # ignored face -> no match
