import os
import uuid
import gc

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url


def _db_name(url: str) -> str:
    """Last path segment of a DB URL (the database name), minus any query."""
    return url.strip().rsplit("/", 1)[-1].split("?")[0]


def _is_safe_test_db(url: str) -> bool:
    """Return whether the URL names the dedicated PostgreSQL test database."""
    if not url:
        return False
    parsed = make_url(url)
    return (
        parsed.drivername == "postgresql+psycopg"
        and bool(parsed.database)
        and "test" in parsed.database.lower()
    )


# Deployment-specific FRAMEWISE_* settings that `backend/.env` supplies to the
# app but must never leak into the test process (they override test-intended
# defaults even when a test delenv's the OS var, because pydantic-settings
# re-reads the env file on every Settings() instantiation).
_ENV_FILE_LEAK_KEYS = (
    "FRAMEWISE_DATABASE_URL",
    "FRAMEWISE_ML_REMOTE_URI",
    "FRAMEWISE_ML_REMOTE_TOKEN",
    "FRAMEWISE_SOURCE_ROOTS",
)


def _neutralize_env_file() -> None:
    """Stop `backend/.env` from configuring the test process.

    pytest runs from backend/, so Settings' relative `env_file=".env"` finds the
    developer's live config (live Postgres URL, remote-ML URI/token, real source
    roots). Tests that `monkeypatch.delenv(...)` an OS var still get the .env
    value back through the dotenv source, so the only reliable neutralization is
    to disable the env-file source for the whole test session and drop any
    already-exported values. Tests keep full control via monkeypatch.setenv
    (OS env beats defaults) or explicit Settings(...) kwargs."""
    from framewise.config import Settings

    Settings.model_config["env_file"] = None
    for key in _ENV_FILE_LEAK_KEYS:
        os.environ.pop(key, None)


def pytest_configure(config):
    """Require an explicitly configured, dedicated PostgreSQL test database."""
    test_url = os.environ.get("FRAMEWISE_TEST_DATABASE_URL", "")
    _neutralize_env_file()
    if not _is_safe_test_db(test_url):
        raise pytest.UsageError(
            "FRAMEWISE_TEST_DATABASE_URL must use postgresql+psycopg and name "
            "a database containing 'test'"
        )
    os.environ["FRAMEWISE_DATABASE_URL"] = test_url


@pytest.fixture(autouse=True)
def test_schema_url(monkeypatch, request):
    """Give every test its own PostgreSQL schema and make it the app default."""
    # The generated API contract owns one module-level schema because rebuilding
    # an app and schema for every generated operation is prohibitively slow.
    if request.node.path.name == "test_contract.py":
        yield os.environ["FRAMEWISE_DATABASE_URL"]
        return
    from framewise.api.deps import get_engine
    from framewise.db.session import make_engine

    base_url = os.environ["FRAMEWISE_TEST_DATABASE_URL"]
    schema_name = f"fw_test_{uuid.uuid4().hex}"
    control_engine = make_engine(base_url)
    with control_engine.begin() as connection:
        extensions = set(
            connection.execute(
                text(
                    "SELECT extname FROM pg_extension "
                    "WHERE extname IN ('vector', 'pg_trgm')"
                )
            ).scalars()
        )
        if extensions != {"vector", "pg_trgm"}:
            pytest.fail("test database requires vector and pg_trgm extensions")
        connection.execute(text(f'CREATE SCHEMA "{schema_name}"'))
        connection.execute(
            text(
                f'CREATE TABLE "{schema_name}".alembic_version '
                "(version_num varchar(32) NOT NULL PRIMARY KEY)"
            )
        )
        connection.execute(
            text(
                f'INSERT INTO "{schema_name}".alembic_version (version_num) '
                "VALUES ('20260903_review_perf')"
            )
        )

    parsed = make_url(base_url)
    query = dict(parsed.query)
    query["options"] = f"-csearch_path={schema_name},public"
    query["application_name"] = schema_name
    schema_url = parsed.set(query=query).render_as_string(hide_password=False)
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", schema_url)
    get_engine.cache_clear()

    yield schema_url

    try:
        gc.collect()
        if get_engine.cache_info().currsize:
            cached_engine = get_engine()
            cached_engine.dispose()
        get_engine.cache_clear()
        with control_engine.begin() as connection:
            connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE application_name = :application_name "
                    "AND pid <> pg_backend_pid()"
                ),
                {"application_name": schema_name},
            )
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
    finally:
        control_engine.dispose()


@pytest.fixture()
def tmp_db_url(test_schema_url):
    return test_schema_url


import shutil
import subprocess
from pathlib import Path


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        pytest.skip("ffmpeg not on PATH")
    return exe


@pytest.fixture()
def data_dir(tmp_path) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    return d


@pytest.fixture()
def video_clip(tmp_path):
    """Factory: make a small real H.264/AAC mp4 with the given name/seconds.
    Each unique name produces distinct content (different sine frequency) so
    multiple clips in the same test don't hash-deduplicate in upsert_video."""
    def _make(name: str = "clip.mp4", seconds: int = 2) -> Path:
        out = tmp_path / name
        # Vary the sine frequency by name so clips with different names have
        # different content hashes (prevents content-hash deduplication in tests
        # that create multiple clips, e.g. test_pipeline_integration).
        freq = 440 + (hash(name) % 1000)
        subprocess.run([
            _ffmpeg(), "-y", "-f", "lavfi", "-i",
            f"testsrc=duration={seconds}:size=320x240:rate=10",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-shortest", str(out),
        ], check=True, capture_output=True)
        return out
    return _make


@pytest.fixture()
def faces_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "fixtures" / "faces"


@pytest.fixture()
def face_image(faces_dir):
    """Factory returning the path to a named fixture face image."""
    def _get(name: str) -> Path:
        p = faces_dir / name
        if not p.exists():
            pytest.skip(f"face fixture {name} not present")
        return p
    return _get


@pytest.fixture()
def face_clip(tmp_path, faces_dir):
    """Factory: loop a public-domain fixture face jpg into a short H.264 clip so
    the real detect/embed/cluster pipeline has a face to find on sampled frames."""
    def _make(face_file: str, out_name: str, seconds: int = 3) -> Path:
        src = faces_dir / face_file
        if not src.exists():
            pytest.skip(f"face fixture {face_file} not present")
        out = tmp_path / out_name
        subprocess.run([
            _ffmpeg(), "-y", "-loop", "1", "-i", str(src),
            "-t", str(seconds), "-r", "10",
            "-vf", "scale=480:480:force_original_aspect_ratio=increase,crop=480:480",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", str(out),
        ], check=True, capture_output=True)
        return out
    return _make
