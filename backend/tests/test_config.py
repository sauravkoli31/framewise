import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from framewise.config import Settings


def test_source_roots_are_realpathed_and_listed(tmp_path, monkeypatch):
    real = tmp_path / "media"
    real.mkdir()
    link = tmp_path / "media-link"
    link.symlink_to(real)
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", f"{link}:{real}")
    s = Settings()
    # symlinked + duplicate roots collapse to the single canonical realpath
    assert s.source_roots == [real.resolve()]
    assert all(isinstance(p, Path) and p.is_absolute() for p in s.source_roots)


def test_source_roots_use_platform_path_separator(tmp_path, monkeypatch):
    """Windows uses ``;`` so drive-letter colons remain part of each path."""
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    monkeypatch.setattr(os, "pathsep", ";")
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", f"{first};{second}")

    assert Settings().source_roots == [first.resolve(), second.resolve()]


def test_defaults(monkeypatch):
    monkeypatch.delenv("FRAMEWISE_SOURCE_ROOTS", raising=False)
    s = Settings()
    assert s.bind_host == "127.0.0.1"
    assert s.source_roots == []
    assert s.password_hash is None


def test_model_root_defaults_under_data_dir(monkeypatch, tmp_path):
    data = tmp_path / "data"
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(data))
    monkeypatch.delenv("FRAMEWISE_MODEL_ROOT", raising=False)

    assert Settings().model_root == data / "models"


def test_model_root_can_be_overridden(monkeypatch, tmp_path):
    model_root = tmp_path / "model-cache"
    monkeypatch.setenv("FRAMEWISE_MODEL_ROOT", str(model_root))

    assert Settings().model_root == model_root


# --- issue #30: previously-scattered os.environ reads now live on Settings --
# (api/app.py, jobs/queue.py, worker/loop.py, worker/__main__.py,
# media/keyframes.py, media/frames.py used to read these FRAMEWISE_* vars
# directly; FRAMEWISE_JOB_LEASE_SECONDS was even duplicated between
# jobs/queue.py and worker/loop.py). These fields are the single source now.

_SCATTERED_KNOB_ENVS = (
    "FRAMEWISE_STATIC_DIR",
    "FRAMEWISE_JOB_LEASE_SECONDS",
    "FRAMEWISE_WORKER_CONCURRENCY",
    "FRAMEWISE_WORKER_ROLE",
    "FRAMEWISE_DETECTION_FLOOR_STEP",
    "FRAMEWISE_DETECTION_FLOOR_MAX",
    "FRAMEWISE_FFMPEG_HWACCEL",
    "FRAMEWISE_FRAME_WORKERS",
    "FRAMEWISE_SCAN_WORKERS",
)


def test_scattered_knobs_default_matches_old_hardcoded_defaults(monkeypatch):
    for key in _SCATTERED_KNOB_ENVS:
        monkeypatch.delenv(key, raising=False)
    s = Settings()
    assert s.static_dir is None
    assert s.job_lease_seconds == 1200
    assert s.worker_concurrency == 1
    assert s.worker_role == "all"
    assert s.detection_floor_step == 4.0
    assert s.detection_floor_max == 30
    assert s.ffmpeg_hwaccel == "auto"
    assert s.frame_workers == min(8, os.cpu_count() or 4)
    assert s.scan_workers == 8


def test_scattered_knobs_read_from_their_env_vars(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_STATIC_DIR", str(tmp_path))
    monkeypatch.setenv("FRAMEWISE_JOB_LEASE_SECONDS", "42")
    monkeypatch.setenv("FRAMEWISE_WORKER_CONCURRENCY", "3")
    monkeypatch.setenv("FRAMEWISE_WORKER_ROLE", "general")
    monkeypatch.setenv("FRAMEWISE_DETECTION_FLOOR_STEP", "2.5")
    monkeypatch.setenv("FRAMEWISE_DETECTION_FLOOR_MAX", "9")
    monkeypatch.setenv("FRAMEWISE_FFMPEG_HWACCEL", "cuda")
    monkeypatch.setenv("FRAMEWISE_FRAME_WORKERS", "5")
    monkeypatch.setenv("FRAMEWISE_SCAN_WORKERS", "6")
    s = Settings()
    assert s.static_dir == str(tmp_path)
    assert s.job_lease_seconds == 42
    assert s.worker_concurrency == 3
    assert s.worker_role == "general"
    assert s.detection_floor_step == 2.5
    assert s.detection_floor_max == 9
    assert s.ffmpeg_hwaccel == "cuda"
    assert s.frame_workers == 5
    assert s.scan_workers == 6


def test_worker_role_rejects_unknown_value(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_WORKER_ROLE", "unknown")

    with pytest.raises(ValidationError):
        Settings()


def test_run_once_and_renew_lease_share_settings_job_lease_seconds(monkeypatch, tmp_path):
    """Regression for issue #30: FRAMEWISE_JOB_LEASE_SECONDS used to be a
    module-level default baked into BOTH worker/loop.py and jobs/queue.py at
    import time, so the two could drift. Both now resolve their `None`
    (unset) lease through the same `get_settings().job_lease_seconds` at call
    time, so a monkeypatched env var is picked up by both."""
    from datetime import datetime, timezone

    from sqlalchemy import text

    import framewise.worker.handlers  # noqa: F401 - registers the NOOP handler
    from framewise.contracts.enums import JobType
    from framewise.db.models import Base
    from framewise.db.session import make_engine, make_session_factory
    from framewise.jobs import queue as q
    from framewise.worker.loop import run_once

    monkeypatch.setenv("FRAMEWISE_JOB_LEASE_SECONDS", "55")

    eng = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        job = q.enqueue(s, JobType.NOOP, {})
        s.commit()
        job_id = job.id

    before = datetime.now(timezone.utc)
    with eng.connect() as conn:
        # lease_seconds omitted -> resolved via get_settings().job_lease_seconds
        assert run_once(conn, "w1") is True
        lease_until = conn.execute(
            text("SELECT lease_until FROM jobs WHERE id=:i"), {"i": job_id}
        ).scalar_one()

    delta = (lease_until - before.replace(tzinfo=None)).total_seconds()
    assert 50 <= delta <= 60, f"expected ~55s lease (not the old 1200s default), got {delta}s"

    # jobs.queue.renew_lease resolves the SAME setting when unset.
    eng2 = make_engine(os.environ["FRAMEWISE_DATABASE_URL"])
    Base.metadata.create_all(eng2)
    Session2 = make_session_factory(eng2)
    with Session2() as s:
        job2 = q.enqueue(s, JobType.NOOP, {})
        s.commit()
        job2_id = job2.id
    with eng2.connect() as conn:
        claimed = q.claim_next(conn, worker_id="w1", lease_seconds=9999)
        assert claimed is not None
        before2 = datetime.now(timezone.utc)
        q.renew_lease(conn, job2_id)  # lease_seconds omitted -> same settings field
        lease_until2 = conn.execute(
            text("SELECT lease_until FROM jobs WHERE id=:i"), {"i": job2_id}
        ).scalar_one()

    delta2 = (lease_until2 - before2.replace(tzinfo=None)).total_seconds()
    assert 50 <= delta2 <= 60, f"expected ~55s lease (not the old 1200s default), got {delta2}s"
