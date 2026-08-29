import os
from framewise.db.models import AppConfig, Base
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.backends import resolve_backend
from framewise.faces.inference import LocalBackend, RemoteBackend


def _session(tmp_path):
    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_local_mode_returns_local(tmp_path, monkeypatch):
    monkeypatch.delenv("FRAMEWISE_ML_REMOTE_URI", raising=False)
    with _session(tmp_path)() as s:
        assert isinstance(resolve_backend(s), LocalBackend)


def test_remote_mode_returns_remote(tmp_path):
    f = _session(tmp_path)
    with f() as s:
        s.add_all([AppConfig(key="ml.mode", value="remote"),
                   AppConfig(key="ml.remote_uri", value="http://gpu:8001"),
                   AppConfig(key="ml.remote_token", value="tok")])
        s.commit()
    with f() as s:
        b = resolve_backend(s)
        assert isinstance(b, RemoteBackend)
        assert b.base_url == "http://gpu:8001" and b.token == "tok"
