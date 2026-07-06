import os
import sys
import tempfile

import pytest


def _db_name(url: str) -> str:
    """Last path segment of a DB URL (the database name), minus any query."""
    return url.strip().rsplit("/", 1)[-1].split("?")[0]


def _is_safe_test_db(url: str) -> bool:
    """True if `url` is a throwaway/test database the suite may freely write to.

    SQLite (file or :memory:) is always a throwaway in tests. For server DBs
    (Postgres etc.) only obvious test databases are allowed — the database name
    must end in `_test` or contain `test`. Anything else (e.g. the live
    `framewise` DB) is treated as unsafe."""
    u = (url or "").strip().lower()
    if not u or u.startswith("sqlite"):
        return True
    return _db_name(u).endswith("_test") or "test" in _db_name(u)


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
    """Safety net: never let the test suite write to a non-test database.

    `backend/.env` points FRAMEWISE_DATABASE_URL at the live Postgres `framewise`
    DB, so any test that doesn't pin its own SQLite would write into real data
    (this happened once — the legacy API tests seeded hundreds of junk Source
    rows into the live DB). `_neutralize_env_file()` removes that leak at the
    source, so in normal runs the redirect below never fires; it stays as
    defense-in-depth for anyone whose shell still exports a live
    FRAMEWISE_DATABASE_URL. Here we resolve the effective DB URL the app would
    use; if it's a non-test, non-SQLite database we redirect the WHOLE session to
    a throwaway SQLite (default) or hard-abort when FRAMEWISE_TEST_DB_STRICT=1.

    Tests that pin their own per-test SQLite still override this; the redirect
    only governs the default engine that unpinned tests would otherwise share."""
    _neutralize_env_file()

    from framewise.config import get_settings

    url = get_settings().database_url or ""
    if _is_safe_test_db(url):
        return

    name = _db_name(url)
    if os.environ.get("FRAMEWISE_TEST_DB_STRICT") == "1":
        pytest.exit(
            f"ABORTING: FRAMEWISE_DATABASE_URL points at non-test database "
            f"'{name}'. Point it at a *_test database or a sqlite:/// URL to run "
            f"tests.",
            returncode=3,
        )

    safe = os.path.join(tempfile.mkdtemp(prefix="framewise-test-db-"), "test.db")
    os.environ["FRAMEWISE_DATABASE_URL"] = f"sqlite:///{safe}"
    # Drop any engine cached against the unsafe URL (get_settings is uncached and
    # re-reads the env var, which takes precedence over .env in pydantic-settings).
    try:
        from framewise.api.deps import get_engine

        get_engine.cache_clear()
    except Exception:  # pragma: no cover - defensive
        pass
    sys.stderr.write(
        "\n" + "=" * 78 + "\n"
        f"  DB SAFETY: blocked the test suite from using non-test database '{name}'.\n"
        f"  Redirected this session to a throwaway SQLite:\n    {safe}\n"
        "  (set FRAMEWISE_TEST_DB_STRICT=1 to hard-abort instead; point\n"
        "   FRAMEWISE_DATABASE_URL at a *_test DB or sqlite to choose your own.)\n"
        + "=" * 78 + "\n"
    )


@pytest.fixture()
def tmp_db_url(tmp_path):
    return f"sqlite:///{tmp_path / 'framewise.db'}"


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
