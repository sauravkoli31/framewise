import os
import pytest

from framewise.contracts.enums import VideoStatus
from framewise.db.models import Base, Source, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.inference import RemoteUnavailable
from framewise.media.handlers import _video_txn


def _video(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="m", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/x/a.mp4", content_hash="h",
                  filename="a.mp4", status=VideoStatus.DETECTING.value)
        s.add(v); s.commit()
        vid = v.id
    return eng, vid


def test_remote_unavailable_does_not_mark_failed(tmp_path):
    eng, vid = _video(tmp_path)
    with eng.connect() as conn:
        with pytest.raises(RemoteUnavailable):
            with _video_txn({"conn": conn}, vid):
                raise RemoteUnavailable("gpu box down")
    Session = make_session_factory(eng)
    with Session() as s:
        assert s.get(Video, vid).status == VideoStatus.DETECTING.value  # NOT failed


def test_other_error_marks_failed(tmp_path):
    eng, vid = _video(tmp_path)
    with eng.connect() as conn:
        with pytest.raises(ValueError):
            with _video_txn({"conn": conn}, vid):
                raise ValueError("real bug")
    Session = make_session_factory(eng)
    with Session() as s:
        assert s.get(Video, vid).status == VideoStatus.FAILED.value
