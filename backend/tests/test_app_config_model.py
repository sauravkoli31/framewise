import os
from framewise.db.models import AppConfig, Base
from framewise.db.session import make_engine, make_session_factory


def test_app_config_roundtrip(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        s.add(AppConfig(key="ml.mode", value="remote"))
        s.commit()
    with Session() as s:
        row = s.get(AppConfig, "ml.mode")
        assert row is not None and row.value == "remote"
        assert row.updated_at is not None
