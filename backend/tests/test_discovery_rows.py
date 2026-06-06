from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, WatchHistory
from framewise.discovery.rows import recently_added, unwatched, same_folder, with_same_people


def _setup(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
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
        s.add(Face(video_id=a.id, frame_id=fr.id, det_index=0, bbox="[]", det_score=0.9,
                   crop_sha="0"*64, quality_flags=0, aligned=True, person_id=p.id))
        fr2 = DetectionFrame(video_id=c.id, ts_seconds=1, image_sha="y"*64); s.add(fr2); s.flush()
        s.add(Face(video_id=c.id, frame_id=fr2.id, det_index=0, bbox="[]", det_score=0.9,
                   crop_sha="1"*64, quality_flags=0, aligned=True, person_id=p.id))
        s.commit()
        assert [v.id for v in same_folder(s, a.id)] == [b.id]            # same source, not self
        assert c.id in [v.id for v in with_same_people(s, a.id)]         # shares Mom
        assert b.id not in [v.id for v in with_same_people(s, a.id)]     # no shared person
