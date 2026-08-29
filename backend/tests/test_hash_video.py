import os
"""Tests for the HASH_VIDEO background handler.

Mirrors the direct-call pattern used in test_embed_reference.py:
  handler(payload, {"conn": conn, "job_id": N})
Uses a fresh legacy database DB per test (no shared state).
"""
from pathlib import Path

import framewise.media.handlers  # noqa: F401  (registers HASH_VIDEO handler)
from framewise.contracts.identity import content_hash
from framewise.db.models import Base, Source, Video
from framewise.db.session import make_engine, make_session_factory
from framewise.media.handlers import hash_video


def _setup(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    return eng, Session


def _make_source_and_video(Session, abs_path: str, placeholder: str = "placeholder00",
                           deleted: bool = False) -> int:
    with Session() as s:
        src = Source(label="s", root_path=str(Path(abs_path).parent))
        s.add(src)
        s.flush()
        v = Video(
            source_id=src.id,
            abs_path=abs_path,
            content_hash=placeholder,
            filename=Path(abs_path).name,
            status="pending",
            deleted=deleted,
        )
        s.add(v)
        s.commit()
        return v.id


def _run(eng, video_id: int) -> None:
    with eng.connect() as conn:
        hash_video({"video_id": video_id}, {"conn": conn, "job_id": 1})


# ---------------------------------------------------------------------------
# (a) happy path: real file → content_hash stored correctly
# ---------------------------------------------------------------------------
def test_hash_video_updates_content_hash(tmp_path):
    eng, Session = _setup(tmp_path)

    # Create a real file with known content.
    media_file = tmp_path / "clip.mp4"
    media_file.write_bytes(b"fake video bytes 1234")

    vid_id = _make_source_and_video(Session, str(media_file), placeholder="deadbeef00000000")

    _run(eng, vid_id)

    with Session() as s:
        v = s.get(Video, vid_id)
        expected = content_hash(media_file)
        assert v.content_hash == expected
        assert v.content_hash != "deadbeef00000000"


# ---------------------------------------------------------------------------
# (b) missing file: handler must NOT raise; placeholder hash left intact
# ---------------------------------------------------------------------------
def test_hash_video_missing_file_no_raise(tmp_path):
    eng, Session = _setup(tmp_path)

    ghost_path = str(tmp_path / "ghost.mp4")  # does not exist
    placeholder = "aabbccdd00000000"
    vid_id = _make_source_and_video(Session, ghost_path, placeholder=placeholder)

    # Must not raise.
    _run(eng, vid_id)

    with Session() as s:
        v = s.get(Video, vid_id)
        # Placeholder is unchanged — not cleared on error.
        assert v.content_hash == placeholder


# ---------------------------------------------------------------------------
# (c) deleted video: handler returns immediately, no side-effects
# ---------------------------------------------------------------------------
def test_hash_video_deleted_video_noop(tmp_path):
    eng, Session = _setup(tmp_path)

    media_file = tmp_path / "video.mp4"
    media_file.write_bytes(b"some content")
    placeholder = "1234567890abcdef"
    vid_id = _make_source_and_video(Session, str(media_file),
                                    placeholder=placeholder, deleted=True)

    _run(eng, vid_id)

    with Session() as s:
        v = s.get(Video, vid_id)
        # Handler must not touch a deleted video.
        assert v.content_hash == placeholder


# ---------------------------------------------------------------------------
# (d) non-existent video_id: handler returns without error
# ---------------------------------------------------------------------------
def test_hash_video_nonexistent_video_id_noop(tmp_path):
    eng, Session = _setup(tmp_path)
    # No video in DB at all — must not raise.
    _run(eng, video_id=999)


# ---------------------------------------------------------------------------
# (e) JobType and payload model wire-up
# ---------------------------------------------------------------------------
def test_hash_video_jobtype_and_payload():
    from framewise.contracts.enums import JobType
    from framewise.contracts.payloads import PAYLOAD_MODELS, HashVideoPayload

    assert JobType.HASH_VIDEO == "hash_video"
    assert PAYLOAD_MODELS[JobType.HASH_VIDEO] is HashVideoPayload
    p = HashVideoPayload(video_id=42)
    assert p.video_id == 42
