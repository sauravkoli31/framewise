import os
from framewise.db.models import AppConfig, Base
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.backends import resolve_ml_config


def _session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_defaults_when_empty(tmp_path, monkeypatch):
    monkeypatch.delenv("FRAMEWISE_ML_REMOTE_URI", raising=False)
    monkeypatch.delenv("FRAMEWISE_ML_REMOTE_TOKEN", raising=False)
    with _session(tmp_path)() as s:
        cfg = resolve_ml_config(s)
    assert cfg.mode == "local" and cfg.remote_uri == "" and cfg.batch_size == 16
    assert cfg.timeout_seconds == 60.0


def test_env_remote_uri_selects_remote_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_URI", "http://gpu:8001")
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", "envtok")
    with _session(tmp_path)() as s:
        cfg = resolve_ml_config(s)
    assert cfg.mode == "remote"
    assert cfg.remote_uri == "http://gpu:8001" and cfg.remote_token == "envtok"


def test_db_overrides_env(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_URI", "http://env:8001")
    f = _session(tmp_path)
    with f() as s:
        s.add_all([AppConfig(key="ml.mode", value="remote"),
                   AppConfig(key="ml.remote_uri", value="http://db:8001"),
                   AppConfig(key="ml.batch_size", value="8")])
        s.commit()
    with f() as s:
        cfg = resolve_ml_config(s)
    assert cfg.mode == "remote" and cfg.remote_uri == "http://db:8001" and cfg.batch_size == 8
