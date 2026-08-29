# Remote ML — Phase C: Config + Runtime Toggle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Persist ML mode/remote config in an `app_config` table, resolve it (DB → env → default) into a frozen `MlConfig`, pick the inference backend per `DETECT_FACES` job from it, and expose `/api/ml-config` GET/PUT/test so the UI can toggle local↔remote with no restart.

**Architecture:** New `AppConfig` key-value model + Alembic migration. `faces/backends.py` adds `MlConfig`, `resolve_ml_config(session)` (single read point: DB row → env Setting → built-in default), and `resolve_backend(session)` → `LocalBackend` or `RemoteBackend`. `detect_faces` resolves both the backend and the chunk `batch_size` per job (so a UI toggle takes effect within one loop). A new `ml_config` router reads/writes the rows (token always redacted) and preflights a remote.

**Tech Stack:** SQLAlchemy 2.0, Alembic, FastAPI, httpx, pytest.

**Spec:** `docs/superpowers/specs/2026-06-14-remote-ml-processing-design.md` — "Configuration" + "API surface" (ml-config). Failure handling (health watch, claim gating) is Phase D; the frontend is Phase E.

---

## File Structure

- `backend/framewise/db/models.py` (modify) — add `AppConfig` model.
- `backend/framewise/alembic/versions/f1a2b3c4d5e6_app_config.py` (new) — create `app_config` table; `down_revision='e7a8b9c0d1e2'` (current head).
- `backend/framewise/faces/backends.py` (new) — `MlConfig`, `resolve_ml_config`, `resolve_backend`. One responsibility: pick + configure the inference backend.
- `backend/framewise/faces/handlers.py` (modify) — `detect_faces` uses `resolve_backend(s)` + `resolve_ml_config(s).batch_size` instead of `LocalBackend()` + the `DETECT_BATCH_FRAMES` constant.
- `backend/framewise/api/routers/ml_config.py` (new) — GET/PUT/test endpoints (token redacted).
- `backend/framewise/api/app.py` (modify) — mount the router under `/api`.
- Tests: `test_app_config_model.py`, `test_resolve_ml_config.py`, `test_resolve_backend.py`, `test_api_ml_config.py` (new); existing `test_faces_handlers.py` is the wiring regression guard.

**Conventions:** tests run from `backend/` with the venv; pytest 9.x — rc authoritative. Tests build the schema via `Base.metadata.create_all` (so the `AppConfig` model suffices for tests; the migration is for prod DBs). Mutating API routes go through the app's existing `HostOriginGuard` + password auth. Commits plain.

---

## Task 1: `AppConfig` model + migration

**Files:** Modify `backend/framewise/db/models.py`; Create `backend/framewise/alembic/versions/f1a2b3c4d5e6_app_config.py`; Test `backend/tests/test_app_config_model.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_app_config_model.py`:
```python
from framewise.db.models import AppConfig, Base
from framewise.db.session import make_engine, make_session_factory


def test_app_config_roundtrip(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path / 'db.retired embedded database'}")
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        s.add(AppConfig(key="ml.mode", value="remote"))
        s.commit()
    with Session() as s:
        row = s.get(AppConfig, "ml.mode")
        assert row is not None and row.value == "remote"
        assert row.updated_at is not None
```

- [ ] **Step 2: Run → FAIL**

Run: `cd backend && pytest -q tests/test_app_config_model.py`
Expected: FAIL (`ImportError: cannot import name 'AppConfig'`).

- [ ] **Step 3: Add the model**

In `backend/framewise/db/models.py`, add (after the existing imports `DateTime` is already imported via the model usage; `utcnow` and `Base` already exist):
```python
class AppConfig(Base):
    """Small key-value store for runtime config that both the API and worker
    processes read (e.g. ml.mode, ml.remote_uri). Survives restart; one source
    of truth across processes."""
    __tablename__ = "app_config"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
```

- [ ] **Step 4: Run → PASS**

Run: `cd backend && pytest -q tests/test_app_config_model.py`
Expected: PASS.

- [ ] **Step 5: Create the Alembic migration**

Create `backend/framewise/alembic/versions/f1a2b3c4d5e6_app_config.py`:
```python
"""app_config key-value store

Revision ID: f1a2b3c4d5e6
Revises: e7a8b9c0d1e2
Create Date: 2026-06-15 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f1a2b3c4d5e6'
down_revision: Union[str, Sequence[str], None] = 'e7a8b9c0d1e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'app_config',
        sa.Column('key', sa.String(), nullable=False),
        sa.Column('value', sa.Text(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('key'),
    )


def downgrade() -> None:
    op.drop_table('app_config')
```

- [ ] **Step 6: Verify the migration applies on a fresh DB**

Run: `cd backend && alembic upgrade head` against a throwaway DB:
```bash
cd backend && FRAMEWISE_DATA_DIR=$(mktemp -d) python -c "
from alembic.config import Config; from alembic import command
import tempfile, os
db = os.path.join(tempfile.mkdtemp(), 'm.retired embedded database')
cfg = Config('alembic.ini'); cfg.set_main_option('sqlalchemy.url', f'retired embedded database:///{db}')
command.upgrade(cfg, 'head')
import sqlalchemy as sa
e = sa.create_engine(f'retired embedded database:///{db}')
assert 'app_config' in sa.inspect(e).get_table_names()
print('migration ok: app_config present')
"
```
Expected: `migration ok: app_config present`. (If `alembic.ini` needs a different url mechanism, adapt — the goal is to confirm `upgrade head` creates `app_config` with no chain error.)

- [ ] **Step 7: Commit**

```bash
git add backend/framewise/db/models.py backend/framewise/alembic/versions/f1a2b3c4d5e6_app_config.py backend/tests/test_app_config_model.py
git commit -m "feat(db): app_config key-value table + migration (Phase C)"
```

---

## Task 2: `MlConfig` + `resolve_ml_config` + `resolve_backend`

**Files:** Create `backend/framewise/faces/backends.py`; Test `backend/tests/test_resolve_ml_config.py`, `backend/tests/test_resolve_backend.py`

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_resolve_ml_config.py`:
```python
from framewise.db.models import AppConfig, Base
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.backends import resolve_ml_config


def _session(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path / 'db.retired embedded database'}")
    Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_defaults_when_empty(tmp_path, monkeypatch):
    monkeypatch.delenv("FRAMEWISE_ML_REMOTE_URI", raising=False)
    monkeypatch.delenv("FRAMEWISE_ML_REMOTE_TOKEN", raising=False)
    with _session(tmp_path)() as s:
        cfg = resolve_ml_config(s)
    assert cfg.mode == "local" and cfg.remote_uri == "" and cfg.batch_size == 16
    assert cfg.timeout_seconds == 60.0


def test_env_supplies_remote_creds(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_URI", "http://gpu:8001")
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", "envtok")
    with _session(tmp_path)() as s:
        cfg = resolve_ml_config(s)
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
```

Create `backend/tests/test_resolve_backend.py`:
```python
from framewise.db.models import AppConfig, Base
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.backends import resolve_backend
from framewise.faces.inference import LocalBackend, RemoteBackend


def _session(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path / 'db.retired embedded database'}")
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
```

- [ ] **Step 2: Run → FAIL**

Run: `cd backend && pytest -q tests/test_resolve_ml_config.py tests/test_resolve_backend.py`
Expected: FAIL (`ModuleNotFoundError: framewise.faces.backends`).

- [ ] **Step 3: Create `backend/framewise/faces/backends.py`**

```python
"""Resolve the ML inference config (DB row -> env -> built-in default) and pick
the backend from it. `resolve_ml_config` is the single read point shared by the
worker (per-job) and the ml-config API."""
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.config import get_settings
from framewise.db.models import AppConfig
from framewise.faces.inference import InferenceBackend, LocalBackend, RemoteBackend

_DEFAULTS = {
    "ml.mode": "local",
    "ml.remote_uri": "",
    "ml.remote_token": "",
    "ml.timeout_seconds": "60",
    "ml.batch_size": "16",
}


@dataclass(frozen=True)
class MlConfig:
    mode: str            # "local" | "remote"
    remote_uri: str
    remote_token: str
    timeout_seconds: float
    batch_size: int


def resolve_ml_config(session: Session) -> MlConfig:
    """DB value -> env default -> built-in default, per key."""
    rows = {r.key: r.value for r in session.scalars(select(AppConfig))}
    s = get_settings()

    def pick(key: str, env: str = "") -> str:
        db_val = rows.get(key)
        if db_val:
            return db_val
        if env:
            return env
        return _DEFAULTS[key]

    return MlConfig(
        mode=pick("ml.mode"),
        remote_uri=pick("ml.remote_uri", s.ml_remote_uri),
        remote_token=pick("ml.remote_token", s.ml_remote_token),
        timeout_seconds=float(pick("ml.timeout_seconds")),
        batch_size=int(pick("ml.batch_size")),
    )


def backend_for(cfg: MlConfig) -> InferenceBackend:
    if cfg.mode == "remote":
        return RemoteBackend(cfg.remote_uri, cfg.remote_token, timeout=cfg.timeout_seconds)
    return LocalBackend()


def resolve_backend(session: Session) -> InferenceBackend:
    return backend_for(resolve_ml_config(session))
```

- [ ] **Step 4: Run → PASS**

Run: `cd backend && pytest -q tests/test_resolve_ml_config.py tests/test_resolve_backend.py`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/backends.py backend/tests/test_resolve_ml_config.py backend/tests/test_resolve_backend.py
git commit -m "feat(faces): MlConfig + resolve_ml_config + resolve_backend (Phase C)"
```

---

## Task 3: Per-job backend + batch-size resolution in `detect_faces`

**Files:** Modify `backend/framewise/faces/handlers.py`; Test `backend/tests/test_faces_handlers.py` (existing e2e guard)

- [ ] **Step 1: Baseline** — `cd backend && pytest -q tests/test_faces_handlers.py` → PASS. If not, STOP/BLOCKED.

- [ ] **Step 2: Swap the import + constant for resolution**

In `backend/framewise/faces/handlers.py`:
(a) change `from framewise.faces.inference import LocalBackend` to `from framewise.faces.backends import resolve_ml_config, backend_for`.
(b) The module constant `DETECT_BATCH_FRAMES = 16` (and its comment) is now superseded — remove it.
(c) In `detect_faces`, replace the line `backend = LocalBackend()` with:
```python
        cfg = resolve_ml_config(s)
        backend = backend_for(cfg)
```
(d) In the chunk loop header, replace `DETECT_BATCH_FRAMES` with `cfg.batch_size`:
```python
        for start in range(0, len(frames), cfg.batch_size):
            chunk = frames[start:start + cfg.batch_size]
```
Everything else (image read, `backend.process_frames(images)`, `det_index`, crop save, `Face` insert, `assign_online`/`RECLUSTER` tail) stays identical. `s` is the session already bound in the `_video_txn` context.

- [ ] **Step 3: Run the e2e + integration guards**

Run: `cd backend && pytest -q tests/test_faces_handlers.py tests/test_pipeline_integration.py`
Expected: PASS — with no `app_config` rows, `resolve_ml_config` defaults to `local` + batch 16, so behavior is identical to before.

- [ ] **Step 4: Commit**

```bash
git add backend/framewise/faces/handlers.py
git commit -m "feat(faces): resolve backend + batch_size per DETECT_FACES job (Phase C)"
```

---

## Task 4: `/api/ml-config` router (GET / PUT / test)

**Files:** Create `backend/framewise/api/routers/ml_config.py`; Modify `backend/framewise/api/app.py`; Test `backend/tests/test_api_ml_config.py`

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_api_ml_config.py`:
```python
from fastapi.testclient import TestClient

from framewise.api.app import create_app


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    return TestClient(create_app(), base_url="http://localhost",
                      raise_server_exceptions=False)


def test_get_defaults_local(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    r = c.get("/api/ml-config")
    assert r.status_code == 200
    body = r.json()["data"]
    assert body["mode"] == "local" and body["token_set"] is False
    assert "remote_token" not in body  # never echoed


def test_put_then_get_redacts_token(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    r = c.put("/api/ml-config", json={"mode": "remote",
              "remote_uri": "http://gpu:8001", "remote_token": "secret",
              "timeout_seconds": 30, "batch_size": 8},
              headers={"origin": "http://localhost"})
    assert r.status_code == 200
    body = c.get("/api/ml-config").json()["data"]
    assert body["mode"] == "remote" and body["remote_uri"] == "http://gpu:8001"
    assert body["token_set"] is True and body["batch_size"] == 8
    assert "secret" not in r.text and "secret" not in c.get("/api/ml-config").text
```

- [ ] **Step 2: Run → FAIL**

Run: `cd backend && pytest -q tests/test_api_ml_config.py`
Expected: FAIL (404 — route not mounted).

- [ ] **Step 3: Create the router**

Create `backend/framewise/api/routers/ml_config.py`:
```python
"""Read/write the ML processing config (app_config rows) and preflight a remote.
The token is stored as-is (a shared secret, single-user local-first) but NEVER
echoed back — responses only report whether one is set."""
from fastapi import APIRouter, Body

from framewise.api.deps import get_engine
from framewise.contracts.envelope import error, ok
from framewise.db.models import AppConfig
from framewise.db.session import make_session_factory
from framewise.faces.backends import resolve_ml_config

router = APIRouter()

_KEYS = {
    "mode": "ml.mode",
    "remote_uri": "ml.remote_uri",
    "remote_token": "ml.remote_token",
    "timeout_seconds": "ml.timeout_seconds",
    "batch_size": "ml.batch_size",
}


def _public(cfg) -> dict:
    return {
        "mode": cfg.mode,
        "remote_uri": cfg.remote_uri,
        "token_set": bool(cfg.remote_token),
        "timeout_seconds": cfg.timeout_seconds,
        "batch_size": cfg.batch_size,
    }


@router.get("/ml-config")
def get_ml_config():
    with make_session_factory(get_engine())() as s:
        return ok(_public(resolve_ml_config(s)))


@router.put("/ml-config")
def put_ml_config(
    mode: str = Body(...),
    remote_uri: str = Body(""),
    remote_token: str | None = Body(None),
    timeout_seconds: float = Body(60),
    batch_size: int = Body(16),
):
    if mode not in ("local", "remote"):
        return error("bad_mode", "mode must be local or remote")
    updates = {
        "ml.mode": mode,
        "ml.remote_uri": remote_uri,
        "ml.timeout_seconds": str(timeout_seconds),
        "ml.batch_size": str(batch_size),
    }
    # Only overwrite the token when a new one is supplied (None = leave as-is).
    if remote_token is not None:
        updates["ml.remote_token"] = remote_token
    with make_session_factory(get_engine())() as s:
        for key, value in updates.items():
            row = s.get(AppConfig, key)
            if row is None:
                s.add(AppConfig(key=key, value=value))
            else:
                row.value = value
        s.commit()
        return ok(_public(resolve_ml_config(s)))


@router.post("/ml-config/test")
def test_ml_config(
    remote_uri: str = Body(...),
    remote_token: str | None = Body(None),
    timeout_seconds: float = Body(10),
):
    import httpx
    with make_session_factory(get_engine())() as s:
        cfg = resolve_ml_config(s)
    token = remote_token if remote_token is not None else cfg.remote_token
    base = remote_uri.rstrip("/")
    headers = {"Authorization": f"Bearer {token}"}
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            h = client.get(f"{base}/healthz")
            h.raise_for_status()
            hw = client.get(f"{base}/v1/hardware", headers=headers)
            hw.raise_for_status()
        return ok({"ok": True, "hardware": hw.json(), "error": None})
    except Exception as e:  # noqa: BLE001 — surface any preflight failure to the UI
        return ok({"ok": False, "hardware": None, "error": str(e)})
```

- [ ] **Step 4: Mount the router**

In `backend/framewise/api/app.py`, alongside the other `app.include_router(..., prefix="/api")` lines, add:
```python
    from framewise.api.routers import ml_config as ml_config_router
    app.include_router(ml_config_router.router, prefix="/api")
```
(Match the existing import/include style in that file — some routers are imported at top, some inline; follow whichever the file uses.)

- [ ] **Step 5: Run → PASS**

Run: `cd backend && pytest -q tests/test_api_ml_config.py`
Expected: PASS (2 tests).

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/api/routers/ml_config.py backend/framewise/api/app.py backend/tests/test_api_ml_config.py
git commit -m "feat(api): /api/ml-config GET/PUT/test with token redaction (Phase C)"
```

---

## Task 5: Full backend suite green

- [ ] **Step 1:** `cd backend && python -m pytest tests/ -W ignore >/dev/null 2>&1; echo rc=$?` → `rc=0`. If a migration-drift or schema test exists and trips, ensure the `AppConfig` model and the migration agree (both create the same `app_config` columns).
- [ ] **Step 2:** Commit only if something needed touching.
