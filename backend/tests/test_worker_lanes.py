from types import SimpleNamespace

from framewise.contracts.enums import JobType
from framewise.db.models import Base
from framewise.db.session import make_engine
from framewise.faces.backends import MlConfig
from framewise.worker import launcher, loop
from framewise.worker.health import RemoteHealth


def _engine(tmp_db_url):
    eng = make_engine(tmp_db_url)
    Base.metadata.create_all(eng)
    return eng


def test_worker_tick_forwards_static_lane_filters(monkeypatch, tmp_db_url):
    eng = _engine(tmp_db_url)
    captured = {}

    monkeypatch.setattr(
        "framewise.faces.backends.resolve_ml_config",
        lambda _session: MlConfig("local", "", "", 60.0, 16),
    )

    def _run_once(_conn, worker_id, **kwargs):
        captured.update(kwargs)
        return False

    monkeypatch.setattr(loop, "run_once", _run_once)

    assert loop.worker_tick(
        eng,
        "general-1",
        RemoteHealth(),
        include_types=None,
        exclude_types={JobType.DETECT_FACES},
    ) is False
    assert captured["include_types"] is None
    assert captured["exclude_types"] == {JobType.DETECT_FACES}


def test_unhealthy_remote_pauses_only_detect_lane(monkeypatch, tmp_db_url):
    eng = _engine(tmp_db_url)
    captured = {}
    remote = MlConfig("remote", "http://ml:8001", "", 60.0, 16)
    health = RemoteHealth(healthy=False)

    monkeypatch.setattr(
        "framewise.faces.backends.resolve_ml_config", lambda _session: remote
    )
    monkeypatch.setattr("framewise.worker.health.refresh_if_due", lambda *_a, **_k: None)

    def _run_once(_conn, worker_id, **kwargs):
        captured.update(kwargs)
        return False

    monkeypatch.setattr(loop, "run_once", _run_once)

    loop.worker_tick(
        eng,
        "detect-1",
        health,
        include_types={JobType.DETECT_FACES},
    )

    assert captured["include_types"] == {JobType.DETECT_FACES}
    assert captured["exclude_types"] == {JobType.DETECT_FACES}


def test_launcher_translates_configured_role_to_loop_filters(monkeypatch, tmp_path):
    captured = {}
    settings = SimpleNamespace(
        data_dir=tmp_path,
        database_url="postgresql+psycopg://unused/unused",
        worker_role="detect",
    )
    engine = object()

    monkeypatch.setattr(launcher, "get_settings", lambda: settings)
    monkeypatch.setattr(launcher, "make_engine", lambda _url: engine)
    monkeypatch.setattr(launcher, "worker_id", lambda: "detect-1")

    def _run_forever(_engine, **kwargs):
        captured["engine"] = _engine
        captured.update(kwargs)

    monkeypatch.setattr(launcher, "run_forever", _run_forever)

    launcher.run_one()

    assert captured == {
        "engine": engine,
        "worker_id": "detect-1",
        "include_types": {JobType.DETECT_FACES},
        "exclude_types": None,
    }
