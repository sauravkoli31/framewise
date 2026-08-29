import os
# backend/tests/test_faces_recluster_handler_automerge.py
from unittest.mock import patch
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame
from framewise.contracts.enums import VideoStatus


def test_recluster_job_runs_auto_merge_before_ready():
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"]); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a",
                  status=VideoStatus.CLUSTERING.value); s.add(v); s.commit()
        vid = v.id

    seen = {}

    def fake_merge(session, **kw):
        # capture the video's status at the moment auto-merge runs
        from framewise.db.models import Video as V
        seen["status_at_merge"] = session.get(V, vid).status
        return {"merged_groups": 0, "persons_removed": 0}

    import framewise.faces.handlers as handlers
    with patch("framewise.faces.merge.auto_merge_persons", side_effect=fake_merge) as m:
        with eng.connect() as conn:
            handlers.recluster_job({}, {"conn": conn})
            conn.commit()
    assert m.called
    assert seen["status_at_merge"] == VideoStatus.CLUSTERING.value   # ran before READY flip
    with Session() as s:
        assert s.get(Video, vid).status == VideoStatus.READY.value
