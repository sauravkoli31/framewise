import os

import pytest
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video

PG = os.environ.get("FRAMEWISE_TEST_DATABASE_URL")


@pytest.mark.skipif(not PG, reason="no Postgres test URL (Integer is 64-bit on legacy database anyway)")
def test_video_size_above_int32_roundtrips_on_postgres():
    # Regression: a >2GB file size (bytes) exceeds Postgres INT4 (~2.15e9). The
    # size column must be BIGINT; before the fix this raised NumericValueOutOfRange.
    eng = make_engine(PG)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    big = 3_425_790_733  # ~3.4 GB, > INT32 max (2_147_483_647)
    Session = make_session_factory(eng)
    try:
        with Session() as s:
            src = Source(label="t", root_path="/t"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/t/v", content_hash="h",
                      filename="v.mp4", size=big)
            s.add(v); s.commit()
            vid = v.id
        with Session() as s:
            assert s.get(Video, vid).size == big
    finally:
        Base.metadata.drop_all(eng)
        eng.dispose()
