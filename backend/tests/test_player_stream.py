import os
import pytest
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video
from framewise.player.stream import resolve_video_path, StreamError


def _setup(tmp_db_url):
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_resolves_video_inside_root(tmp_path):
    root = tmp_path / "media"; root.mkdir()
    f = root / "a.mp4"; f.write_bytes(b"x")
    Session = _setup(os.environ["FRAMEWISE_DATABASE_URL"])
    with Session() as s:
        src = Source(label="m", root_path=str(root)); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path=str(f), content_hash="h", filename="a.mp4"); s.add(v); s.commit()
        assert resolve_video_path(s, v.id, roots=[root]) == f.resolve()


def test_rejects_path_outside_roots(tmp_path):
    root = tmp_path / "media"; root.mkdir()
    outside = tmp_path / "secret.mp4"; outside.write_bytes(b"x")
    Session = _setup(os.environ["FRAMEWISE_DATABASE_URL"])
    with Session() as s:
        src = Source(label="m", root_path=str(root)); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path=str(outside), content_hash="h", filename="x"); s.add(v); s.commit()
        with pytest.raises(StreamError):
            resolve_video_path(s, v.id, roots=[root])


def test_missing_video_raises(tmp_path):
    Session = _setup(os.environ["FRAMEWISE_DATABASE_URL"])
    with Session() as s:
        with pytest.raises(StreamError):
            resolve_video_path(s, 999, roots=[tmp_path])
