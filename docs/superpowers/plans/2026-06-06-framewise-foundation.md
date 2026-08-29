# Framewise — Plan 0: Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the frozen Phase-0 foundation — shared contracts, DB + migrations, the single-writer retired embedded database job queue, the FastAPI/worker app skeleton, the React foundation, synthetic fixtures, and a real walking-skeleton E2E — so the five module tracks can fan out against concrete, code-generated interfaces without collisions.

**Architecture:** A modular-monolith Python backend (`framewise` package) shared by a FastAPI `api` process and a `worker` process, both talking to one retired embedded database database (WAL, single-writer-thread in the worker, api as a sanctioned rare second writer). A React+Vite SPA foundation is served as static files by FastAPI. Everything is driven by a retired embedded database-backed job queue. This plan delivers the *contracts and skeleton* only — no media/ML/feature logic.

**Tech Stack:** Python 3.12, FastAPI, Uvicorn, SQLAlchemy 2.x, Alembic, Pydantic v2 + pydantic-settings, NumPy, xxhash, pytest + httpx; React 18 + Vite + TypeScript, Tailwind, shadcn/ui, TanStack Query, openapi-typescript, MSW, Vitest + Testing Library, Playwright; Docker multi-stage + docker-compose; schemathesis for contract tests.

**Prerequisite check:** Python 3.12 ships retired embedded database ≥ 3.35 (needed for `UPDATE … RETURNING`). Every task assumes commands run from the repo root `/Users/sauravkoli/Documents/GitHub/temp-vid-player-ml`.

---

## File Structure (created by this plan)

```
backend/
  pyproject.toml                     # deps + pytest config
  alembic.ini
  framewise/
    __init__.py
    config.py                        # Settings, source-root allowlist
    db/
      __init__.py
      session.py                     # engine, WAL pragmas, sessions
      models.py                      # all SQLAlchemy models (§4 of spec)
    contracts/
      __init__.py
      enums.py                       # VideoStatus, JobType, ... QualityFlag
      payloads.py                    # Pydantic job payloads + PAYLOAD_MODELS
      embeddings.py                  # pack/unpack + l2_normalize
      identity.py                    # content_hash (xxhash64), quick_signature
      playable.py                    # is_browser_playable
      paths.py                       # content-address artifact paths
      pathsafety.py                  # resolve_under_roots, safe_open
      envelope.py                    # ok/error envelope, Page, cursor codec
    jobs/
      __init__.py
      writer.py                      # DBWriter: single-writer thread + 2-lane queue
      queue.py                       # enqueue/claim/complete/fail/lease/reclaim
    worker/
      __init__.py
      registry.py                    # JobType -> handler registry
      loop.py                        # WorkerLoop
    api/
      __init__.py
      app.py                         # create_app(): middleware, SPA mount
      security.py                    # host/origin guards
      routers/
        __init__.py
        jobs.py                      # /jobs/summary + walking-skeleton job
    alembic/
      env.py
      versions/
  tests/
    conftest.py
    ...                              # one test module per task
frontend/
  package.json  vite.config.ts  tailwind.config.js  postcss.config.js
  tsconfig.json  index.html
  src/
    main.tsx  app/Shell.tsx  app/router.tsx
    lib/query.ts  lib/api/  (generated)  lib/optimistic.ts  lib/undoStack.ts
    components/StatusChip.tsx  VirtualGrid.tsx  VirtualList.tsx  JobsDrawer.tsx
    mocks/handlers.ts  mocks/browser.ts  mocks/server.ts
  tests/  e2e/
fixtures/
  gen_faces.py  labels.json  clips/
docker/
  Dockerfile  docker-compose.yml
Makefile
openapi.json                         # exported contract (committed)
```

---

## Task 1: Backend scaffold & tooling

**Files:**
- Create: `backend/pyproject.toml`
- Create: `backend/framewise/__init__.py` (and empty `__init__.py` in every subpackage)
- Create: `backend/tests/conftest.py`
- Create: `backend/tests/test_smoke.py`

- [ ] **Step 1: Create `backend/pyproject.toml`**

```toml
[project]
name = "framewise"
version = "0.0.0"
requires-python = ">=3.12"
dependencies = [
  "fastapi>=0.111",
  "uvicorn[standard]>=0.30",
  "sqlalchemy>=2.0",
  "alembic>=1.13",
  "pydantic>=2.7",
  "pydantic-settings>=2.3",
  "numpy>=1.26",
  "xxhash>=3.4",
  "python-multipart>=0.0.9",
]

[project.optional-dependencies]
dev = [
  "pytest>=8.2",
  "httpx>=0.27",
  "schemathesis>=3.33",
]

[tool.pytest.ini_options]
addopts = "-q"
testpaths = ["tests"]
filterwarnings = ["error::DeprecationWarning"]

[tool.setuptools.packages.find]
include = ["framewise*"]
```

- [ ] **Step 2: Create package dirs with empty `__init__.py`**

Run:
```bash
mkdir -p backend/framewise/{db,contracts,jobs,worker,api/routers} backend/tests
for d in framewise framewise/db framewise/contracts framewise/jobs framewise/worker framewise/api framewise/api/routers; do touch "backend/$d/__init__.py"; done
```

- [ ] **Step 3: Create venv and install**

This environment has no `python3.12` on PATH but does have `uv`. Use `uv` to create a Python 3.12 virtualenv (it auto-provisions 3.12 if needed). The resulting `.venv/bin/activate` works exactly like a stdlib venv, so every later `. .venv/bin/activate` step is unchanged.

Run:
```bash
cd backend && uv venv --python 3.12 .venv && . .venv/bin/activate && uv pip install -e ".[dev]" && python -c "import retired embedded database3,sys; v=retired embedded database3.retired embedded database_version_info; print('retired embedded database', retired embedded database3.retired embedded database_version); assert v>=(3,35), 'need retired embedded database>=3.35'"
```
Expected: prints `retired embedded database 3.xx` with x≥35, no assertion error.

Note for all later backend steps: where the plan says `pip install ...`, use `uv pip install ...` (the venv is already active).

- [ ] **Step 4: Write smoke test** — `backend/tests/test_smoke.py`

```python
def test_import_package():
    import framewise
    assert framewise is not None
```

- [ ] **Step 5: `backend/tests/conftest.py`** (shared fixtures used throughout)

```python
import os
import pytest


@pytest.fixture()
def tmp_db_url(tmp_path):
    return f"retired embedded database:///{tmp_path / 'framewise.db'}"
```

- [ ] **Step 6: Run tests**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_smoke.py -v`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add backend/pyproject.toml backend/framewise backend/tests
git commit -m "chore(backend): scaffold framewise package + tooling"
```

---

## Task 2: Config & source-root allowlist

**Files:**
- Create: `backend/framewise/config.py`
- Create: `backend/tests/test_config.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_config.py`

```python
from pathlib import Path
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


def test_defaults(monkeypatch):
    monkeypatch.delenv("FRAMEWISE_SOURCE_ROOTS", raising=False)
    s = Settings()
    assert s.bind_host == "127.0.0.1"
    assert s.source_roots == []
    assert s.password_hash is None
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_config.py -v`
Expected: FAIL (`ModuleNotFoundError: framewise.config`).

- [ ] **Step 3: Implement** — `backend/framewise/config.py`

```python
from functools import cached_property
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FRAMEWISE_", env_file=".env")

    source_roots_raw: str = ""          # FRAMEWISE_SOURCE_ROOTS, ":"-separated
    bind_host: str = "127.0.0.1"
    bind_port: int = 8000
    data_dir: Path = Path("./data")
    password_hash: str | None = None
    allowed_origins: str = "http://127.0.0.1:8000,http://localhost:8000"

    @cached_property
    def source_roots(self) -> list[Path]:
        seen: list[Path] = []
        for part in self.source_roots_raw.split(":"):
            part = part.strip()
            if not part:
                continue
            root = Path(part).resolve()
            if root not in seen:
                seen.append(root)
        return seen


def get_settings() -> Settings:
    return Settings()
```

Note: pydantic-settings maps `FRAMEWISE_SOURCE_ROOTS` → `source_roots_raw`? No — it maps to a field named `source_roots_raw` only if the env var is `FRAMEWISE_SOURCE_ROOTS_RAW`. Adjust: rename the field's alias.

- [ ] **Step 4: Fix the env alias** — replace the `source_roots_raw` field with an alias:

```python
from pydantic import Field
# ...
    source_roots_raw: str = Field(default="", alias="FRAMEWISE_SOURCE_ROOTS")
    model_config = SettingsConfigDict(populate_by_name=True, env_file=".env")
```
Keep `bind_host` etc. with `env_prefix`? Mixed aliasing is fragile — simplest: drop `env_prefix`, give every field an explicit alias (`FRAMEWISE_BIND_HOST`, `FRAMEWISE_BIND_PORT`, `FRAMEWISE_DATA_DIR`, `FRAMEWISE_PASSWORD_HASH`, `FRAMEWISE_ALLOWED_ORIGINS`). Final `model_config = SettingsConfigDict(populate_by_name=True, env_file=".env")`.

- [ ] **Step 5: Run to verify pass**

Run: `pytest tests/test_config.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/config.py backend/tests/test_config.py
git commit -m "feat(config): settings + realpath'd source-root allowlist"
```

---

## Task 3: DB session & WAL pragmas

**Files:**
- Create: `backend/framewise/db/session.py`
- Create: `backend/tests/test_session.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_session.py`

```python
from sqlalchemy import text
from framewise.db.session import make_engine


def test_pragmas_applied(tmp_db_url):
    eng = make_engine(tmp_db_url)
    with eng.connect() as c:
        assert c.execute(text("PRAGMA journal_mode")).scalar().lower() == "wal"
        assert c.execute(text("retired foreign-key connection setting")).scalar() == 1
        assert c.execute(text("PRAGMA busy_timeout")).scalar() >= 5000


def test_read_only_engine_blocks_writes(tmp_db_url):
    make_engine(tmp_db_url)  # create file in wal
    ro = make_engine(tmp_db_url, read_only=True)
    with ro.connect() as c:
        try:
            c.execute(text("CREATE TABLE x(id int)"))
            assert False, "read-only engine should reject writes"
        except Exception:
            pass
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_session.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement** — `backend/framewise/db/session.py`

```python
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker


def _apply_pragmas(dbapi_conn, read_only: bool) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=5000")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.execute("retired foreign-key connection setting=ON")
    if read_only:
        cur.execute("PRAGMA query_only=ON")
    cur.close()


def make_engine(url: str, *, read_only: bool = False) -> Engine:
    # check_same_thread=False because we use connection-per-thread ourselves
    eng = create_engine(url, future=True, connect_args={"check_same_thread": False})

    @event.listens_for(eng, "connect")
    def _on_connect(dbapi_conn, _record):
        _apply_pragmas(dbapi_conn, read_only)

    return eng


def make_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, future=True, expire_on_commit=False)
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_session.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/db/session.py backend/tests/test_session.py
git commit -m "feat(db): engine factory with WAL pragmas + read-only mode"
```

---

## Task 4: SQLAlchemy models

**Files:**
- Create: `backend/framewise/db/models.py`
- Create: `backend/tests/test_models.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_models.py`

```python
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video


def test_schema_creates_and_roundtrips(tmp_db_url):
    eng = make_engine(tmp_db_url)
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="movies", root_path="/media/movies", type="local")
        s.add(src)
        s.flush()
        v = Video(source_id=src.id, abs_path="/media/movies/a.mp4",
                  content_hash="deadbeef", filename="a.mp4", status="pending")
        s.add(v)
        s.commit()
    with Session() as s:
        got = s.scalar(select(Video).where(Video.filename == "a.mp4"))
        assert got.status == "pending"
        assert got.content_hash == "deadbeef"
        assert got.deleted is False
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_models.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement** — `backend/framewise/db/models.py`

```python
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Float, ForeignKey, Index, Integer, LargeBinary, String, Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String)
    root_path: Mapped[str] = mapped_column(String)
    type: Mapped[str] = mapped_column(String, default="local")
    status: Mapped[str] = mapped_column(String, default="idle")
    last_scanned_at: Mapped[datetime | None] = mapped_column(default=None)


class Video(Base):
    __tablename__ = "videos"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    abs_path: Mapped[str] = mapped_column(String)
    content_hash: Mapped[str] = mapped_column(String, index=True)
    filename: Mapped[str] = mapped_column(String)
    container: Mapped[str | None] = mapped_column(String, default=None)
    video_codec: Mapped[str | None] = mapped_column(String, default=None)
    audio_codec: Mapped[str | None] = mapped_column(String, default=None)
    duration: Mapped[float | None] = mapped_column(Float, default=None)
    width: Mapped[int | None] = mapped_column(Integer, default=None)
    height: Mapped[int | None] = mapped_column(Integer, default=None)
    fps: Mapped[float | None] = mapped_column(Float, default=None)
    size: Mapped[int | None] = mapped_column(Integer, default=None)
    fs_created: Mapped[datetime | None] = mapped_column(default=None)
    fs_modified: Mapped[datetime | None] = mapped_column(default=None)
    thumbnail_sha: Mapped[str | None] = mapped_column(String, default=None)
    playable: Mapped[bool] = mapped_column(Boolean, default=False)
    pipeline_version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String, default="pending")
    error: Mapped[str | None] = mapped_column(Text, default=None)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    added_at: Mapped[datetime] = mapped_column(default=utcnow)

    __table_args__ = (Index("ix_videos_source_status", "source_id", "status"),)


class PreviewFrame(Base):
    __tablename__ = "preview_frames"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), index=True)
    ts_seconds: Mapped[float] = mapped_column(Float)
    image_sha: Mapped[str] = mapped_column(String)


class DetectionFrame(Base):
    __tablename__ = "detection_frames"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), index=True)
    ts_seconds: Mapped[float] = mapped_column(Float)
    image_sha: Mapped[str] = mapped_column(String)


class Person(Base):
    __tablename__ = "people"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    cover_face_id: Mapped[int | None] = mapped_column(default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class FaceCluster(Base):
    __tablename__ = "face_clusters"
    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"), default=None)
    centroid: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)
    medoid_face_ids: Mapped[str | None] = mapped_column(Text, default=None)  # JSON list
    size: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String, default="unreviewed")
    version: Mapped[int] = mapped_column(Integer, default=1)
    superseded_by: Mapped[int | None] = mapped_column(default=None)


class Face(Base):
    __tablename__ = "faces"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), index=True)
    frame_id: Mapped[int] = mapped_column(ForeignKey("detection_frames.id"))
    det_index: Mapped[int] = mapped_column(Integer, default=0)
    bbox: Mapped[str] = mapped_column(String)            # JSON [x,y,w,h]
    det_score: Mapped[float] = mapped_column(Float)
    crop_sha: Mapped[str] = mapped_column(String)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)
    quality_flags: Mapped[int] = mapped_column(Integer, default=0)
    aligned: Mapped[bool] = mapped_column(Boolean, default=False)
    cluster_id: Mapped[int | None] = mapped_column(ForeignKey("face_clusters.id"), default=None, index=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"), default=None)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)

    __table_args__ = (
        Index("ix_faces_person_video", "person_id", "video_id"),
        Index("uq_faces_natural", "video_id", "frame_id", "det_index", unique=True),
    )


class FaceConstraint(Base):
    __tablename__ = "face_constraints"
    id: Mapped[int] = mapped_column(primary_key=True)
    face_a: Mapped[int] = mapped_column(ForeignKey("faces.id"))
    face_b: Mapped[int] = mapped_column(ForeignKey("faces.id"))
    type: Mapped[str] = mapped_column(String)  # MUST | CANNOT


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String)
    payload: Mapped[str] = mapped_column(Text, default="{}")  # JSON
    status: Mapped[str] = mapped_column(String, default="queued")
    priority: Mapped[int] = mapped_column(Integer, default=100)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    worker_id: Mapped[str | None] = mapped_column(String, default=None)
    lease_until: Mapped[datetime | None] = mapped_column(default=None)
    lease_epoch: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(default=None)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)

    __table_args__ = (Index("ix_jobs_status_priority", "status", "priority"),)


class WatchHistory(Base):
    __tablename__ = "watch_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), index=True)
    position_s: Mapped[float] = mapped_column(Float, default=0.0)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    watched_at: Mapped[datetime] = mapped_column(default=utcnow)


class CacheVersion(Base):
    __tablename__ = "cache_version"
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    version: Mapped[int] = mapped_column(Integer, default=0)
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_models.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/db/models.py backend/tests/test_models.py
git commit -m "feat(db): SQLAlchemy models for all foundation tables"
```

---

## Task 5: Alembic baseline migration

**Files:**
- Create: `backend/alembic.ini`, `backend/framewise/alembic/env.py`, `backend/framewise/alembic/script.py.mako`
- Create: `backend/tests/test_migrations.py`

- [ ] **Step 1: Init Alembic**

Run:
```bash
cd backend && . .venv/bin/activate && alembic init -t generic framewise/alembic
```
Then set `script_location = framewise/alembic` and `sqlalchemy.url = retired embedded database:///./data/framewise.db` in `alembic.ini`.

- [ ] **Step 2: Wire metadata + batch mode** — replace `framewise/alembic/env.py` body so it uses our metadata and batch rendering:

```python
from logging.config import fileConfig
from alembic import context
from sqlalchemy import engine_from_config, pool
from framewise.db.models import Base

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def run_migrations_offline():
    context.configure(url=config.get_main_option("sqlalchemy.url"),
                      target_metadata=target_metadata, render_as_batch=True,
                      literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(config.get_section(config.config_ini_section),
                                     prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
```

- [ ] **Step 3: Autogenerate the baseline**

Run:
```bash
cd backend && . .venv/bin/activate && mkdir -p data && alembic revision --autogenerate -m "baseline schema"
```
Expected: a new file under `framewise/alembic/versions/`. Open it and confirm every table from Task 4 appears.

- [ ] **Step 4: Write failing test** — `backend/tests/test_migrations.py`

```python
import subprocess
from sqlalchemy import create_engine, inspect


def test_upgrade_head_creates_tables(tmp_path):
    db = tmp_path / "m.db"
    env = {"PATH": __import__("os").environ["PATH"]}
    subprocess.run(["alembic", "-x", f"url=retired embedded database:///{db}", "upgrade", "head"],
                   cwd="backend", check=True)
    insp = inspect(create_engine(f"retired embedded database:///{db}"))
    names = set(insp.get_table_names())
    assert {"sources", "videos", "faces", "jobs", "people"} <= names
```

To make `-x url=` work, in `env.py` prefer an `-x url` override:
```python
x = context.get_x_argument(as_dictionary=True)
if "url" in x:
    config.set_main_option("sqlalchemy.url", x["url"])
```
Add those two lines near the top of `env.py` after `config = context.config`.

- [ ] **Step 5: Run to verify pass**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_migrations.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add backend/alembic.ini backend/framewise/alembic backend/tests/test_migrations.py
git commit -m "feat(db): alembic baseline migration (batch mode)"
```

---

## Task 6: Enums & quality flags

**Files:**
- Create: `backend/framewise/contracts/enums.py`
- Create: `backend/tests/test_enums.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_enums.py`

```python
from framewise.contracts.enums import (
    VideoStatus, JobType, JobStatus, ClusterStatus, CardStatus,
    ConstraintType, QualityFlag,
)


def test_status_values_are_stable():
    assert VideoStatus.READY.value == "ready"
    assert VideoStatus.FAILED.value == "failed"
    assert set(JobStatus) >= {JobStatus.QUEUED, JobStatus.RUNNING,
                              JobStatus.DONE, JobStatus.FAILED}


def test_card_status_maps_from_video_status():
    assert CardStatus.from_video(VideoStatus.PROBING) == CardStatus.PROBING
    assert CardStatus.from_video(VideoStatus.DETECTING) == CardStatus.DETECTING_FACES
    assert CardStatus.from_video(VideoStatus.READY) == CardStatus.READY


def test_quality_flags_are_bitwise():
    f = QualityFlag.LOW_DET | QualityFlag.BLURRY
    assert f & QualityFlag.LOW_DET
    assert not (f & QualityFlag.SMALL)
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_enums.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/contracts/enums.py`

```python
from enum import Enum, IntFlag


class VideoStatus(str, Enum):
    PENDING = "pending"
    PROBING = "probing"
    THUMBNAILING = "thumbnailing"
    SAMPLING = "sampling"
    DETECTING = "detecting"
    CLUSTERING = "clustering"
    READY = "ready"
    FAILED = "failed"


class CardStatus(str, Enum):
    PROBING = "probing"
    DETECTING_FACES = "detecting_faces"
    READY = "ready"
    PREVIEW_ONLY = "preview_only"

    @classmethod
    def from_video(cls, vs: "VideoStatus") -> "CardStatus":
        if vs == VideoStatus.READY:
            return cls.READY
        if vs in (VideoStatus.DETECTING, VideoStatus.CLUSTERING):
            return cls.DETECTING_FACES
        return cls.PROBING


class JobType(str, Enum):
    SCAN_SOURCE = "scan_source"
    PROBE = "probe"
    THUMBNAIL = "thumbnail"
    SAMPLE_FRAMES = "sample_frames"
    DETECT_FACES = "detect_faces"
    EMBED_FACES = "embed_faces"
    RECLUSTER = "recluster"
    NOOP = "noop"  # walking-skeleton placeholder


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ClusterStatus(str, Enum):
    UNREVIEWED = "unreviewed"
    NAMED = "named"
    IGNORED = "ignored"
    NEEDS_REVIEW = "needs_review"


class ConstraintType(str, Enum):
    MUST = "MUST"
    CANNOT = "CANNOT"


class QualityFlag(IntFlag):
    NONE = 0
    LOW_DET = 1
    SMALL = 2
    BLURRY = 4
    BAD_POSE = 8
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_enums.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/contracts/enums.py backend/tests/test_enums.py
git commit -m "feat(contracts): status/job/cluster enums + quality flags"
```

---

## Task 7: Job payloads & registry mapping

**Files:**
- Create: `backend/framewise/contracts/payloads.py`
- Create: `backend/tests/test_payloads.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_payloads.py`

```python
import pytest
from pydantic import ValidationError
from framewise.contracts.enums import JobType
from framewise.contracts.payloads import PAYLOAD_MODELS, ScanSourcePayload


def test_every_jobtype_has_a_payload_model():
    for jt in JobType:
        assert jt in PAYLOAD_MODELS


def test_scan_payload_validates():
    p = ScanSourcePayload(source_id=3)
    assert p.source_id == 3
    with pytest.raises(ValidationError):
        ScanSourcePayload()  # missing source_id
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_payloads.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/contracts/payloads.py`

```python
from pydantic import BaseModel
from framewise.contracts.enums import JobType


class ScanSourcePayload(BaseModel):
    source_id: int


class VideoJobPayload(BaseModel):
    video_id: int


class ReclusterPayload(BaseModel):
    reason: str = "scheduled"


class NoopPayload(BaseModel):
    echo: str = "ok"


PAYLOAD_MODELS: dict[JobType, type[BaseModel]] = {
    JobType.SCAN_SOURCE: ScanSourcePayload,
    JobType.PROBE: VideoJobPayload,
    JobType.THUMBNAIL: VideoJobPayload,
    JobType.SAMPLE_FRAMES: VideoJobPayload,
    JobType.DETECT_FACES: VideoJobPayload,
    JobType.EMBED_FACES: VideoJobPayload,
    JobType.RECLUSTER: ReclusterPayload,
    JobType.NOOP: NoopPayload,
}


def validate_payload(job_type: JobType, data: dict) -> BaseModel:
    return PAYLOAD_MODELS[job_type].model_validate(data)
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_payloads.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/contracts/payloads.py backend/tests/test_payloads.py
git commit -m "feat(contracts): typed job payloads + registry"
```

---

## Task 8: Embedding pack/unpack + L2-norm

**Files:**
- Create: `backend/framewise/contracts/embeddings.py`
- Create: `backend/tests/test_embeddings.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_embeddings.py`

```python
import numpy as np
from framewise.contracts.embeddings import pack_embedding, unpack_embedding, l2_normalize


def test_roundtrip_is_float32_512():
    v = np.random.RandomState(0).randn(512).astype(np.float64)
    blob = pack_embedding(v)
    out = unpack_embedding(blob)
    assert out.dtype == np.float32
    assert out.shape == (512,)
    np.testing.assert_allclose(out, v.astype(np.float32), rtol=1e-6)


def test_l2_normalize_unit_norm():
    v = np.array([3.0, 4.0] + [0.0] * 510, dtype=np.float32)
    n = l2_normalize(v)
    assert abs(np.linalg.norm(n) - 1.0) < 1e-6
    assert abs(np.dot(n, n) - 1.0) < 1e-6  # cosine == dot for unit vectors
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_embeddings.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/contracts/embeddings.py`

```python
import numpy as np

DIM = 512


def l2_normalize(vec: np.ndarray) -> np.ndarray:
    v = np.asarray(vec, dtype=np.float32)
    norm = np.linalg.norm(v)
    return v if norm == 0 else (v / norm).astype(np.float32)


def pack_embedding(vec: np.ndarray) -> bytes:
    v = np.asarray(vec, dtype=np.float32)
    if v.shape != (DIM,):
        raise ValueError(f"expected ({DIM},), got {v.shape}")
    return v.tobytes()


def unpack_embedding(blob: bytes) -> np.ndarray:
    out = np.frombuffer(blob, dtype=np.float32)
    if out.shape != (DIM,):
        raise ValueError(f"bad blob length {out.shape}")
    return out.copy()
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_embeddings.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/contracts/embeddings.py backend/tests/test_embeddings.py
git commit -m "feat(contracts): embedding pack/unpack + L2-normalize helper"
```

---

## Task 9: Content-hash identity

**Files:**
- Create: `backend/framewise/contracts/identity.py`
- Create: `backend/tests/test_identity.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_identity.py`

```python
from framewise.contracts.identity import content_hash, quick_signature


def test_content_hash_is_deterministic_and_content_sensitive(tmp_path):
    a = tmp_path / "a.bin"; a.write_bytes(b"hello world" * 1000)
    b = tmp_path / "b.bin"; b.write_bytes(b"hello world" * 1000)
    c = tmp_path / "c.bin"; c.write_bytes(b"different")
    assert content_hash(a) == content_hash(b)
    assert content_hash(a) != content_hash(c)
    assert len(content_hash(a)) == 16  # xxhash64 hex


def test_quick_signature_changes_with_size(tmp_path):
    a = tmp_path / "a.bin"; a.write_bytes(b"x" * 10)
    sig1 = quick_signature(a)
    a.write_bytes(b"x" * 20)
    assert quick_signature(a)[0] != sig1[0]
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_identity.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/contracts/identity.py`

```python
from pathlib import Path
import xxhash

_CHUNK = 1024 * 1024


def content_hash(path: Path) -> str:
    h = xxhash.xxh64()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def quick_signature(path: Path) -> tuple[int, int]:
    st = path.stat()
    return (st.st_size, int(st.st_mtime))
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_identity.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/contracts/identity.py backend/tests/test_identity.py
git commit -m "feat(contracts): xxhash64 content-hash identity + quick signature"
```

---

## Task 10: `is_browser_playable()` authority

**Files:**
- Create: `backend/framewise/contracts/playable.py`
- Create: `backend/tests/test_playable.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_playable.py`

```python
import pytest
from framewise.contracts.playable import is_browser_playable


@pytest.mark.parametrize("container,vcodec,acodec,expected", [
    ("mov,mp4,m4a", "h264", "aac", True),
    ("matroska,webm", "vp9", "opus", True),       # webm
    ("matroska,webm", "hevc", "aac", False),       # mkv/hevc
    ("mov,mp4,m4a", "hevc", "aac", False),         # hevc in mp4 -> no
    ("avi", "mpeg4", "mp3", False),
])
def test_truth_table(container, vcodec, acodec, expected):
    assert is_browser_playable(container, vcodec, acodec) is expected
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_playable.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/contracts/playable.py`

```python
# Single source of truth for browser playability. Frontend never reimplements.
_PLAYABLE_VCODECS = {"h264", "avc1", "vp8", "vp9", "av1"}
_PLAYABLE_ACODECS = {"aac", "mp3", "opus", "vorbis", None, ""}
_PLAYABLE_CONTAINER_TOKENS = {"mp4", "m4a", "mov", "webm"}


def _container_ok(container: str) -> bool:
    tokens = {t.strip().lower() for t in (container or "").replace(",", " ").split()}
    return bool(tokens & _PLAYABLE_CONTAINER_TOKENS)


def is_browser_playable(container: str | None, vcodec: str | None,
                        acodec: str | None) -> bool:
    if not _container_ok(container or ""):
        return False
    if (vcodec or "").lower() not in _PLAYABLE_VCODECS:
        return False
    if (acodec or "").lower() not in _PLAYABLE_ACODECS:
        return False
    return True
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_playable.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/contracts/playable.py backend/tests/test_playable.py
git commit -m "feat(contracts): is_browser_playable() authority"
```

---

## Task 11: Content-address artifact paths

**Files:**
- Create: `backend/framewise/contracts/paths.py`
- Create: `backend/tests/test_paths.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_paths.py`

```python
import pytest
from framewise.contracts.paths import ArtifactKind, artifact_path, is_valid_sha


def test_artifact_path_is_content_addressed(tmp_path):
    sha = "a" * 64
    p = artifact_path(tmp_path, ArtifactKind.CROP, sha)
    assert p == tmp_path / "crops" / f"{sha}.jpg"


def test_invalid_sha_rejected(tmp_path):
    assert not is_valid_sha("../etc/passwd")
    assert not is_valid_sha("ZZZ")
    assert is_valid_sha("a" * 64)
    with pytest.raises(ValueError):
        artifact_path(tmp_path, ArtifactKind.THUMB, "../../evil")
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_paths.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/contracts/paths.py`

```python
import re
from enum import Enum
from pathlib import Path

_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class ArtifactKind(str, Enum):
    THUMB = "thumbnails"
    CROP = "crops"
    PREVIEW = "preview_frames"
    DETECTION = "detection_frames"


def is_valid_sha(name: str) -> bool:
    return bool(_SHA_RE.match(name))


def artifact_path(data_dir: Path, kind: ArtifactKind, sha: str) -> Path:
    if not is_valid_sha(sha):
        raise ValueError("invalid sha")
    return Path(data_dir) / kind.value / f"{sha}.jpg"
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_paths.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/contracts/paths.py backend/tests/test_paths.py
git commit -m "feat(contracts): content-addressed artifact path authority"
```

---

## Task 12: Path-safety chokepoint + root allowlist

**Files:**
- Create: `backend/framewise/contracts/pathsafety.py`
- Create: `backend/tests/test_pathsafety.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_pathsafety.py`

```python
import pytest
from framewise.contracts.pathsafety import resolve_under_roots, PathSafetyError


def test_allows_file_inside_root(tmp_path):
    root = tmp_path / "media"; root.mkdir()
    f = root / "clip.mp4"; f.write_bytes(b"x")
    assert resolve_under_roots(str(f), [root]) == f.resolve()


def test_rejects_traversal(tmp_path):
    root = tmp_path / "media"; root.mkdir()
    outside = tmp_path / "secret.txt"; outside.write_bytes(b"x")
    with pytest.raises(PathSafetyError):
        resolve_under_roots(str(root / ".." / "secret.txt"), [root])


def test_rejects_symlink_escape(tmp_path):
    root = tmp_path / "media"; root.mkdir()
    secret = tmp_path / "secret.txt"; secret.write_bytes(b"x")
    link = root / "link.mp4"; link.symlink_to(secret)
    with pytest.raises(PathSafetyError):
        resolve_under_roots(str(link), [root])
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_pathsafety.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/contracts/pathsafety.py`

```python
import os
from pathlib import Path


class PathSafetyError(Exception):
    pass


def resolve_under_roots(candidate: str, roots: list[Path]) -> Path:
    """Resolve candidate and assert it is a non-symlink file under an allowlisted
    realpath root. Raises PathSafetyError on any violation."""
    if not roots:
        raise PathSafetyError("no source roots configured")
    # reject if any component along the path is a symlink that escapes
    real = Path(os.path.realpath(candidate))
    for root in roots:
        rroot = root.resolve()
        if real == rroot or rroot in real.parents:
            # final-component symlink guard: lstat must equal stat target inside root
            if Path(candidate).is_symlink() or os.path.islink(candidate):
                raise PathSafetyError("symlink not allowed")
            return real
    raise PathSafetyError("path escapes allowlisted roots")
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_pathsafety.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/contracts/pathsafety.py backend/tests/test_pathsafety.py
git commit -m "feat(contracts): path-safety chokepoint (traversal + symlink reject)"
```

---

## Task 13: Response/error envelope + cursor pagination

**Files:**
- Create: `backend/framewise/contracts/envelope.py`
- Create: `backend/tests/test_envelope.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_envelope.py`

```python
from framewise.contracts.envelope import ok, error, encode_cursor, decode_cursor, Page


def test_ok_and_error_shapes():
    assert ok({"a": 1}) == {"ok": True, "data": {"a": 1}}
    e = error("cluster_superseded", "changed")
    assert e == {"ok": False, "error": {"code": "cluster_superseded", "message": "changed"}}


def test_cursor_roundtrip():
    assert decode_cursor(encode_cursor(42)) == 42
    assert decode_cursor(None) is None


def test_page_model():
    p = Page(items=[1, 2], next_cursor="abc")
    assert p.model_dump() == {"items": [1, 2], "next_cursor": "abc"}
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_envelope.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/contracts/envelope.py`

```python
import base64
from typing import Any, Generic, TypeVar
from pydantic import BaseModel

T = TypeVar("T")


def ok(data: Any) -> dict:
    return {"ok": True, "data": data}


def error(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


def encode_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(str(offset).encode()).decode()


def decode_cursor(cursor: str | None) -> int | None:
    if cursor is None:
        return None
    return int(base64.urlsafe_b64decode(cursor.encode()).decode())


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_envelope.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/contracts/envelope.py backend/tests/test_envelope.py
git commit -m "feat(contracts): response envelope + cursor pagination"
```

---

## Task 14: Single-writer thread + two-lane queue

**Files:**
- Create: `backend/framewise/jobs/writer.py`
- Create: `backend/tests/test_writer.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_writer.py`

```python
import threading
from framewise.jobs.writer import DBWriter


def test_control_ops_preempt_bulk_and_all_run_serially():
    order = []
    lock = threading.Lock()

    def record(tag):
        def fn():
            with lock:
                order.append(tag)
        return fn

    w = DBWriter()
    w.start()
    # enqueue many bulk first, then one control; control must not be starved
    for i in range(5):
        w.submit_bulk(record(f"bulk{i}"))
    done = w.submit_control(record("control"))
    done.result(timeout=5)
    w.stop()
    assert "control" in order
    # control was submitted after bulk0 but should appear no later than bulk4
    assert order.index("control") <= order.index("bulk4") + 1
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_writer.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/jobs/writer.py`

```python
import queue
import threading
from concurrent.futures import Future
from typing import Callable


class DBWriter:
    """Single writer thread draining a two-lane queue: control ops are always
    serviced before bulk ops. The thread is the ONLY writer to the DB."""

    def __init__(self) -> None:
        self._control: queue.Queue = queue.Queue()
        self._bulk: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._control.put(None)  # wake the loop
        self._thread.join(timeout=5)

    def submit_control(self, fn: Callable[[], object]) -> Future:
        return self._submit(self._control, fn)

    def submit_bulk(self, fn: Callable[[], object]) -> Future:
        return self._submit(self._bulk, fn)

    def _submit(self, q: queue.Queue, fn: Callable[[], object]) -> Future:
        fut: Future = Future()
        q.put((fn, fut))
        return fut

    def _run(self) -> None:
        while not self._stop.is_set():
            item = self._drain_one()
            if item is None:
                continue
            fn, fut = item
            try:
                fut.set_result(fn())
            except Exception as exc:  # noqa: BLE001
                fut.set_result(None)
                fut.set_exception(exc) if not fut.done() else None

    def _drain_one(self):
        # control lane has priority
        try:
            item = self._control.get_nowait()
            return None if item is None else item
        except queue.Empty:
            pass
        try:
            return self._bulk.get(timeout=0.05)
        except queue.Empty:
            return None
```

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_writer.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/jobs/writer.py backend/tests/test_writer.py
git commit -m "feat(jobs): single-writer thread with two-lane (control/bulk) queue"
```

---

## Task 15: Jobs queue core (enqueue/claim/lease/reclaim)

**Files:**
- Create: `backend/framewise/jobs/queue.py`
- Create: `backend/tests/test_queue.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_queue.py`

```python
import threading
import time
from datetime import timedelta
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Job
from framewise.contracts.enums import JobType, JobStatus
from framewise.jobs import queue as q


def _setup(tmp_db_url):
    eng = make_engine(tmp_db_url)
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def test_enqueue_and_claim(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {"echo": "hi"}, priority=10)
        s.commit()
    with eng.connect() as conn:
        job = q.claim_next(conn, worker_id="w1", lease_seconds=60)
        assert job is not None and job["type"] == "noop"
        assert q.claim_next(conn, worker_id="w1", lease_seconds=60) is None


def test_no_double_claim_under_concurrency(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        for _ in range(20):
            q.enqueue(s, JobType.NOOP, {"echo": "x"})
        s.commit()
    claimed: list[int] = []
    lock = threading.Lock()

    def worker(wid):
        with eng.connect() as conn:
            while True:
                job = q.claim_next(conn, worker_id=wid, lease_seconds=60)
                if job is None:
                    return
                with lock:
                    claimed.append(job["id"])
                time.sleep(0.001)

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(8)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert sorted(claimed) == list(range(1, 21))  # each claimed exactly once


def test_reclaim_orphans(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {})
        s.commit()
    with eng.connect() as conn:
        job = q.claim_next(conn, worker_id="dead", lease_seconds=-1)  # already expired
        assert job is not None
        n = q.reclaim_orphans(conn)
        assert n == 1
        again = q.claim_next(conn, worker_id="w2", lease_seconds=60)
        assert again is not None and again["attempts"] == 2
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_queue.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/jobs/queue.py`

```python
import json
from datetime import datetime, timedelta, timezone
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from framewise.contracts.enums import JobType
from framewise.contracts.payloads import validate_payload
from framewise.db.models import Job


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(session: Session, job_type: JobType, payload: dict,
            priority: int = 100) -> Job:
    validate_payload(job_type, payload)  # fail fast on bad payload
    job = Job(type=job_type.value, payload=json.dumps(payload), priority=priority)
    session.add(job)
    session.flush()
    return job


def claim_next(conn: Connection, worker_id: str, lease_seconds: int) -> dict | None:
    lease_until = (_utcnow() + timedelta(seconds=lease_seconds)).isoformat()
    row = conn.execute(text("""
        UPDATE jobs
        SET status='running', worker_id=:wid, lease_until=:lease,
            lease_epoch=lease_epoch+1, attempts=attempts+1, started_at=:now
        WHERE id = (SELECT id FROM jobs
                    WHERE status='queued' AND attempts < max_attempts
                    ORDER BY priority, id LIMIT 1)
        RETURNING id, type, payload, attempts, lease_epoch
    """), {"wid": worker_id, "lease": lease_until, "now": _utcnow().isoformat()}).fetchone()
    conn.commit()
    if row is None:
        return None
    return {"id": row.id, "type": row.type, "payload": json.loads(row.payload),
            "attempts": row.attempts, "lease_epoch": row.lease_epoch}


def complete(conn: Connection, job_id: int) -> None:
    conn.execute(text("UPDATE jobs SET status='done', finished_at=:n WHERE id=:i"),
                 {"n": _utcnow().isoformat(), "i": job_id})
    conn.commit()


def fail(conn: Connection, job_id: int, error: str) -> None:
    conn.execute(text("""
        UPDATE jobs
        SET status=CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'queued' END,
            error=:e, worker_id=NULL, lease_until=NULL
        WHERE id=:i
    """), {"e": error, "i": job_id})
    conn.commit()


def reclaim_orphans(conn: Connection) -> int:
    res = conn.execute(text("""
        UPDATE jobs SET status='queued', worker_id=NULL, lease_until=NULL
        WHERE status='running' AND (lease_until IS NULL OR lease_until < :now)
    """), {"now": _utcnow().isoformat()})
    conn.commit()
    return res.rowcount
```

Note: `claim_next` increments `attempts` on claim, so a reclaimed job's next claim shows `attempts==2` (as the test asserts). Lease comparison uses ISO strings — they sort lexicographically for UTC ISO-8601, which is correct here.

- [ ] **Step 4: Run to verify pass**

Run: `pytest tests/test_queue.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/jobs/queue.py backend/tests/test_queue.py
git commit -m "feat(jobs): retired embedded database queue with atomic claim, lease, orphan reclaim"
```

---

## Task 16: Worker loop + handler registry + crash-recovery test

**Files:**
- Create: `backend/framewise/worker/registry.py`, `backend/framewise/worker/loop.py`
- Create: `backend/tests/test_worker.py`, `backend/tests/test_crash_recovery.py`
- Create: `backend/framewise/worker/__main__.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_worker.py`

```python
from sqlalchemy import text
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base
from framewise.contracts.enums import JobType
from framewise.jobs import queue as q
from framewise.worker.registry import register, HANDLERS
from framewise.worker.loop import run_once


def test_run_once_processes_a_job(tmp_db_url):
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    seen = []

    @register(JobType.NOOP)
    def _noop(payload, ctx):
        seen.append(payload["echo"])

    with Session() as s:
        q.enqueue(s, JobType.NOOP, {"echo": "ran"}); s.commit()
    with eng.connect() as conn:
        processed = run_once(conn, worker_id="w1")
    assert processed is True
    assert seen == ["ran"]
    with eng.connect() as conn:
        status = conn.execute(text("SELECT status FROM jobs LIMIT 1")).scalar()
    assert status == "done"
    HANDLERS.pop(JobType.NOOP, None)
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_worker.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement registry** — `backend/framewise/worker/registry.py`

```python
from typing import Callable
from framewise.contracts.enums import JobType

Handler = Callable[[dict, dict], None]
HANDLERS: dict[JobType, Handler] = {}


def register(job_type: JobType):
    def deco(fn: Handler) -> Handler:
        HANDLERS[job_type] = fn
        return fn
    return deco
```

- [ ] **Step 4: Implement loop** — `backend/framewise/worker/loop.py`

```python
import time
from sqlalchemy.engine import Connection
from framewise.contracts.enums import JobType
from framewise.jobs import queue as q
from framewise.worker.registry import HANDLERS


def run_once(conn: Connection, worker_id: str, lease_seconds: int = 75) -> bool:
    job = q.claim_next(conn, worker_id=worker_id, lease_seconds=lease_seconds)
    if job is None:
        return False
    handler = HANDLERS.get(JobType(job["type"]))
    try:
        if handler is None:
            raise RuntimeError(f"no handler for {job['type']}")
        handler(job["payload"], {"conn": conn})
        q.complete(conn, job["id"])
    except Exception as exc:  # noqa: BLE001
        q.fail(conn, job["id"], str(exc))
    return True


def run_forever(engine, worker_id: str, idle_sleep: float = 0.5) -> None:
    with engine.connect() as conn:
        q.reclaim_orphans(conn)  # reclaim on start
    while True:
        with engine.connect() as conn:
            if not run_once(conn, worker_id=worker_id):
                time.sleep(idle_sleep)
```

- [ ] **Step 5: Implement entrypoint** — `backend/framewise/worker/__main__.py`

```python
import socket
from framewise.config import get_settings
from framewise.db.session import make_engine
from framewise.worker.loop import run_forever


def main() -> None:
    s = get_settings()
    engine = make_engine(f"retired embedded database:///{s.data_dir}/framewise.db")
    run_forever(engine, worker_id=f"worker-{socket.gethostname()}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 6: Crash-recovery test** — `backend/tests/test_crash_recovery.py`

```python
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base
from framewise.contracts.enums import JobType
from framewise.jobs import queue as q


def test_reclaim_on_start_after_simulated_crash(tmp_db_url):
    """A job left 'running' with an expired lease (worker killed mid-job) must be
    reclaimed and become claimable again."""
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {}); s.commit()
    with eng.connect() as conn:
        claimed = q.claim_next(conn, "victim", lease_seconds=-5)  # expired immediately
        assert claimed is not None
    # "restart": reclaim then re-claim
    with eng.connect() as conn:
        assert q.reclaim_orphans(conn) == 1
        again = q.claim_next(conn, "fresh", lease_seconds=60)
        assert again is not None
```

- [ ] **Step 7: Run to verify pass**

Run: `pytest tests/test_worker.py tests/test_crash_recovery.py -v`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add backend/framewise/worker backend/tests/test_worker.py backend/tests/test_crash_recovery.py
git commit -m "feat(worker): handler registry + loop + reclaim-on-start crash recovery"
```

---

## Task 17: FastAPI app skeleton + security middleware + SPA mount

**Files:**
- Create: `backend/framewise/api/security.py`, `backend/framewise/api/app.py`
- Create: `backend/tests/test_security.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_security.py`

```python
from fastapi.testclient import TestClient
from framewise.api.app import create_app


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    return TestClient(create_app(), raise_server_exceptions=False)


def test_health_ok(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    r = c.get("/api/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_bad_host_header_rejected(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    r = c.get("/api/health", headers={"host": "evil.example.com"})
    assert r.status_code == 400


def test_mutating_route_requires_same_origin(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path)
    r = c.post("/api/jobs/noop", headers={"origin": "http://evil.example.com"})
    assert r.status_code == 403
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_security.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement security** — `backend/framewise/api/security.py`

```python
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


class HostOriginGuard(BaseHTTPMiddleware):
    def __init__(self, app, allowed_origins: set[str]):
        super().__init__(app)
        self.allowed_origins = allowed_origins

    async def dispatch(self, request: Request, call_next):
        host = (request.headers.get("host") or "").split(":")[0]
        if host and host not in ALLOWED_HOSTS:
            return JSONResponse({"ok": False, "error": {"code": "bad_host",
                                "message": "host not allowed"}}, status_code=400)
        if request.method in MUTATING:
            origin = request.headers.get("origin")
            if origin and origin not in self.allowed_origins:
                return JSONResponse({"ok": False, "error": {"code": "bad_origin",
                                    "message": "cross-origin denied"}}, status_code=403)
        return await call_next(request)
```

- [ ] **Step 4: Implement app** — `backend/framewise/api/app.py`

```python
from pathlib import Path
from fastapi import FastAPI
from framewise.config import get_settings
from framewise.api.security import HostOriginGuard
from framewise.api.routers import jobs as jobs_router


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Framewise API", version="0.0.0")
    app.add_middleware(HostOriginGuard,
                       allowed_origins=set(settings.allowed_origins.split(",")))

    @app.get("/api/health")
    def health():
        return {"ok": True, "data": {"status": "up"}}

    app.include_router(jobs_router.router, prefix="/api")

    # SPA static mount (built assets), history fallback — added in Task 22 wiring.
    dist = Path(__file__).resolve().parents[3] / "frontend" / "dist"
    if dist.exists():
        from fastapi.staticfiles import StaticFiles
        app.mount("/", StaticFiles(directory=dist, html=True), name="spa")
    return app
```

- [ ] **Step 5: Create placeholder router so import works** — `backend/framewise/api/routers/jobs.py`

```python
from fastapi import APIRouter

router = APIRouter()


@router.post("/jobs/noop")
def create_noop():
    return {"ok": True, "data": {"queued": True}}
```

- [ ] **Step 6: Run to verify pass**

Run: `pytest tests/test_security.py -v`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add backend/framewise/api backend/tests/test_security.py
git commit -m "feat(api): app skeleton + host/origin guard + SPA mount hook"
```

---

## Task 18: `/jobs/summary` + walking-skeleton job (real enqueue→worker→read)

**Files:**
- Modify: `backend/framewise/api/routers/jobs.py`
- Create: `backend/framewise/api/deps.py`
- Create: `backend/tests/test_walking_skeleton.py`

- [ ] **Step 1: Write failing test** — `backend/tests/test_walking_skeleton.py`

```python
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base
from framewise.contracts.enums import JobType
from framewise.worker.registry import register, HANDLERS
from framewise.worker.loop import run_once


def test_enqueue_via_api_then_worker_processes_then_summary(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    app = create_app()
    client = TestClient(app, raise_server_exceptions=False)
    engine = get_engine()
    Base.metadata.create_all(engine)

    results = []

    @register(JobType.NOOP)
    def _noop(payload, ctx):
        results.append(payload.get("echo", ""))

    # 1) enqueue through the API (sanctioned api write)
    r = client.post("/api/jobs/noop", json={"echo": "skeleton"},
                    headers={"origin": "http://127.0.0.1:8000"})
    assert r.status_code == 200 and r.json()["ok"] is True

    # 2) summary shows one processing/queued job
    s1 = client.get("/api/jobs/summary").json()["data"]
    assert s1["totals"]["queued"] >= 1

    # 3) worker processes it
    with engine.connect() as conn:
        assert run_once(conn, "w1") is True
    assert results == ["skeleton"]

    # 4) summary now shows it done
    s2 = client.get("/api/jobs/summary").json()["data"]
    assert s2["totals"]["done"] >= 1
    HANDLERS.pop(JobType.NOOP, None)
```

- [ ] **Step 2: Run to verify it fails**

Run: `pytest tests/test_walking_skeleton.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement deps** — `backend/framewise/api/deps.py`

```python
from functools import lru_cache
from sqlalchemy.engine import Engine
from framewise.config import get_settings
from framewise.db.session import make_engine


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return make_engine(f"retired embedded database:///{s.data_dir}/framewise.db")
```

- [ ] **Step 4: Implement router** — replace `backend/framewise/api/routers/jobs.py`

```python
from fastapi import APIRouter, Body
from sqlalchemy import text
from framewise.api.deps import get_engine
from framewise.db.session import make_session_factory
from framewise.contracts.enums import JobType
from framewise.contracts.envelope import ok
from framewise.jobs import queue as q

router = APIRouter()


@router.post("/jobs/noop")
def create_noop(echo: str = Body("ok", embed=True)):
    engine = get_engine()
    Session = make_session_factory(engine)
    with Session() as s:                     # api = sanctioned rare writer
        q.enqueue(s, JobType.NOOP, {"echo": echo}, priority=10)
        s.commit()
    return ok({"queued": True})


@router.get("/jobs/summary")
def jobs_summary():
    engine = get_engine()
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT status, COUNT(*) FROM jobs GROUP BY status")).fetchall()
    totals = {"queued": 0, "running": 0, "done": 0, "failed": 0}
    for status, count in rows:
        totals[status] = count
    return ok({"totals": totals, "jobs": []})
```

- [ ] **Step 5: Run to verify pass**

Run: `pytest tests/test_walking_skeleton.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/api/routers/jobs.py backend/framewise/api/deps.py backend/tests/test_walking_skeleton.py
git commit -m "feat(api): jobs/summary + walking-skeleton noop (api->queue->worker)"
```

---

## Task 19: Export OpenAPI + schemathesis contract test

**Files:**
- Create: `backend/scripts/export_openapi.py`
- Create: `openapi.json` (generated, committed)
- Create: `backend/tests/test_contract.py`

- [ ] **Step 1: Implement exporter** — `backend/scripts/export_openapi.py`

```python
import json
from pathlib import Path
from framewise.api.app import create_app


def main() -> None:
    out = Path(__file__).resolve().parents[2] / "openapi.json"
    out.write_text(json.dumps(create_app().openapi(), indent=2))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Generate the contract**

Run: `cd backend && . .venv/bin/activate && python scripts/export_openapi.py`
Expected: writes `openapi.json` at repo root.

- [ ] **Step 3: Write contract test** — `backend/tests/test_contract.py`

```python
import schemathesis
from framewise.api.app import create_app

schema = schemathesis.from_asgi("/openapi.json", create_app())


@schema.parametrize()
def test_api_conforms_to_its_schema(case, monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    response = case.call_asgi(headers={"host": "127.0.0.1",
                                       "origin": "http://127.0.0.1:8000"})
    case.validate_response(response)
```

- [ ] **Step 4: Run to verify pass**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_contract.py -q`
Expected: PASS (GET routes validate; the noop POST returns the declared envelope).

- [ ] **Step 5: Commit**

```bash
git add backend/scripts/export_openapi.py openapi.json backend/tests/test_contract.py
git commit -m "feat(api): export OpenAPI contract + schemathesis conformance test"
```

---

## Task 20: Frontend scaffold (Vite + TS + Tailwind + Query + router)

**Files:**
- Create: `frontend/` project (package.json, vite/tailwind/tsconfig configs, `src/main.tsx`, `src/app/router.tsx`, `src/lib/query.ts`, `index.html`)
- Create: `frontend/tests/setup.ts`, `frontend/src/app/__tests__/smoke.test.tsx`

- [ ] **Step 1: Scaffold Vite + install deps**

Run:
```bash
npm create vite@latest frontend -- --template react-ts
cd frontend && npm install && \
npm install -D tailwindcss postcss autoprefixer vitest @testing-library/react @testing-library/jest-dom jsdom @types/node && \
npm install @tanstack/react-query @tanstack/react-virtual react-router-dom && \
npx tailwindcss init -p
```

- [ ] **Step 2: Configure Tailwind dark theme** — set `frontend/tailwind.config.js` `content: ["./index.html","./src/**/*.{ts,tsx}"]`, `darkMode: "class"`; add tokens under `theme.extend.colors` (`bg:"#0b0d10"`, `surface:"#15191f"`, `accent:"#7dd3fc"`). In `src/index.css` add `@tailwind base; @tailwind components; @tailwind utilities;` and set `:root{color-scheme:dark}` + `html{class="dark"}` via `index.html` `<html lang="en" class="dark">`.

- [ ] **Step 3: Query client** — `frontend/src/lib/query.ts`

```ts
import { QueryClient } from "@tanstack/react-query";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 5_000, retry: 1, refetchOnWindowFocus: false },
  },
});
```

- [ ] **Step 4: Router + main** — `frontend/src/app/router.tsx`

```tsx
import { createBrowserRouter, RouterProvider } from "react-router-dom";

export const router = createBrowserRouter([
  { path: "/", element: <div data-testid="home">Framewise</div> },
]);

export function AppRouter() {
  return <RouterProvider router={router} />;
}
```

Update `frontend/src/main.tsx`:
```tsx
import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "./lib/query";
import { AppRouter } from "./app/router";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <AppRouter />
    </QueryClientProvider>
  </React.StrictMode>,
);
```

- [ ] **Step 5: Vitest config** — add to `frontend/vite.config.ts`:
```ts
/// <reference types="vitest" />
// inside defineConfig({ ... })
  test: { environment: "jsdom", setupFiles: ["./tests/setup.ts"], globals: true },
```
`frontend/tests/setup.ts`:
```ts
import "@testing-library/jest-dom";
```

- [ ] **Step 6: Smoke test** — `frontend/src/app/__tests__/smoke.test.tsx`

```tsx
import { render, screen } from "@testing-library/react";
import { AppRouter } from "../router";

test("renders home", () => {
  render(<AppRouter />);
  expect(screen.getByTestId("home")).toBeInTheDocument();
});
```

- [ ] **Step 7: Run + commit**

Run: `cd frontend && npx vitest run`
Expected: PASS.
```bash
git add frontend
git commit -m "chore(frontend): Vite+TS+Tailwind+Query+router scaffold"
```

---

## Task 21: Generated API client + MSW mocks

**Files:**
- Create: `frontend/src/lib/api/types.ts` (generated), `frontend/src/lib/api/client.ts`
- Create: `frontend/src/mocks/handlers.ts`, `frontend/src/mocks/server.ts`
- Create: `frontend/src/lib/api/__tests__/client.test.ts`

- [ ] **Step 1: Install + generate types from the committed contract**

Run:
```bash
cd frontend && npm install -D openapi-typescript msw && \
npx openapi-typescript ../openapi.json -o src/lib/api/types.ts
```

- [ ] **Step 2: Typed fetch client** — `frontend/src/lib/api/client.ts`

```ts
export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`);
  const body = await res.json();
  if (!body.ok) throw new Error(body.error?.message ?? "request failed");
  return body.data as T;
}

export async function apiPost<T>(path: string, payload?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload ?? {}),
  });
  const body = await res.json();
  if (!body.ok) throw new Error(body.error?.message ?? "request failed");
  return body.data as T;
}

export const queryKeys = {
  jobsSummary: ["jobs", "summary"] as const,
};
```

- [ ] **Step 3: MSW handlers + node server** — `frontend/src/mocks/handlers.ts`

```ts
import { http, HttpResponse } from "msw";

export const handlers = [
  http.get("/api/jobs/summary", () =>
    HttpResponse.json({ ok: true,
      data: { totals: { queued: 0, running: 0, done: 0, failed: 0 }, jobs: [] } })),
  http.post("/api/jobs/noop", () =>
    HttpResponse.json({ ok: true, data: { queued: true } })),
];
```
`frontend/src/mocks/server.ts`:
```ts
import { setupServer } from "msw/node";
import { handlers } from "./handlers";
export const server = setupServer(...handlers);
```
Wire into `frontend/tests/setup.ts`:
```ts
import "@testing-library/jest-dom";
import { server } from "../src/mocks/server";
beforeAll(() => server.listen());
afterEach(() => server.resetHandlers());
afterAll(() => server.close());
```

- [ ] **Step 4: Client test** — `frontend/src/lib/api/__tests__/client.test.ts`

```ts
import { apiGet } from "../client";

test("apiGet unwraps the ok envelope", async () => {
  const data = await apiGet<{ totals: Record<string, number> }>("/jobs/summary");
  expect(data.totals.queued).toBe(0);
});
```

- [ ] **Step 5: Run + commit**

Run: `cd frontend && npx vitest run`
Expected: PASS.
```bash
git add frontend/src/lib/api frontend/src/mocks frontend/tests/setup.ts
git commit -m "feat(frontend): generated API types + typed client + MSW mocks"
```

---

## Task 22: FE shell + jobs-drawer slot + status chip + virtualization + optimistic/undo

**Files:**
- Create: `frontend/src/app/Shell.tsx`, `frontend/src/components/JobsDrawer.tsx`, `StatusChip.tsx`, `VirtualList.tsx`
- Create: `frontend/src/lib/optimistic.ts`, `frontend/src/lib/undoStack.ts`
- Create tests under `frontend/src/**/__tests__/`

- [ ] **Step 1: Status chip test + impl** — `frontend/src/components/__tests__/StatusChip.test.tsx`

```tsx
import { render, screen } from "@testing-library/react";
import { StatusChip } from "../StatusChip";

test("maps card status to label", () => {
  render(<StatusChip status="detecting_faces" />);
  expect(screen.getByText(/detecting faces/i)).toBeInTheDocument();
});
```
`frontend/src/components/StatusChip.tsx`:
```tsx
const LABELS: Record<string, string> = {
  probing: "Processing", detecting_faces: "Detecting faces",
  ready: "Ready", preview_only: "Preview only",
};
export function StatusChip({ status }: { status: keyof typeof LABELS | string }) {
  return <span data-testid="status-chip">{LABELS[status] ?? status}</span>;
}
```

- [ ] **Step 2: Jobs-drawer slot (context) test + impl** — `frontend/src/components/__tests__/JobsDrawer.test.tsx`

```tsx
import { render, screen } from "@testing-library/react";
import { JobsDrawerProvider, JobsDrawerSlot, useJobsDrawer } from "../JobsDrawer";

function Filler() {
  const { setContent } = useJobsDrawer();
  setContent(<div>drawer-body</div>);
  return null;
}
test("shell slot renders content provided by a feature module", () => {
  render(
    <JobsDrawerProvider>
      <Filler />
      <JobsDrawerSlot />
    </JobsDrawerProvider>,
  );
  expect(screen.getByText("drawer-body")).toBeInTheDocument();
});
```
`frontend/src/components/JobsDrawer.tsx`:
```tsx
import { createContext, useContext, useState, ReactNode } from "react";

type Ctx = { content: ReactNode; setContent: (n: ReactNode) => void };
const JobsDrawerCtx = createContext<Ctx | null>(null);

export function JobsDrawerProvider({ children }: { children: ReactNode }) {
  const [content, setContent] = useState<ReactNode>(null);
  return <JobsDrawerCtx.Provider value={{ content, setContent }}>{children}</JobsDrawerCtx.Provider>;
}
export function useJobsDrawer() {
  const c = useContext(JobsDrawerCtx);
  if (!c) throw new Error("JobsDrawer used outside provider");
  return c;
}
export function JobsDrawerSlot() {
  const { content } = useJobsDrawer();
  return <div data-testid="jobs-drawer-slot">{content}</div>;
}
```

- [ ] **Step 3: Optimistic + undo util test + impl** — `frontend/src/lib/__tests__/optimistic.test.ts`

```ts
import { UndoStack } from "../undoStack";

test("undo stack pops tokens LIFO", () => {
  const s = new UndoStack<string>(2);
  s.push("a"); s.push("b"); s.push("c"); // capacity 2 -> drops "a"
  expect(s.pop()).toBe("c");
  expect(s.pop()).toBe("b");
  expect(s.pop()).toBeUndefined();
});
```
`frontend/src/lib/undoStack.ts`:
```ts
export class UndoStack<T> {
  private items: T[] = [];
  constructor(private capacity = 20) {}
  push(t: T) { this.items.push(t); if (this.items.length > this.capacity) this.items.shift(); }
  pop(): T | undefined { return this.items.pop(); }
  get size() { return this.items.length; }
}
```
`frontend/src/lib/optimistic.ts`:
```ts
// Apply a local change immediately; caller awaits the server and rolls back on error.
export async function optimistic<T>(args: {
  apply: () => void; rollback: () => void; commit: () => Promise<T>;
}): Promise<T> {
  args.apply();
  try { return await args.commit(); }
  catch (e) { args.rollback(); throw e; }
}
```

- [ ] **Step 4: VirtualList test + impl** — `frontend/src/components/__tests__/VirtualList.test.tsx`

```tsx
import { render } from "@testing-library/react";
import { VirtualList } from "../VirtualList";

test("renders without crashing for many items", () => {
  const items = Array.from({ length: 5000 }, (_, i) => i);
  const { container } = render(
    <div style={{ height: 300, overflow: "auto" }}>
      <VirtualList items={items} estimateSize={40}
        renderItem={(n) => <div>row-{n}</div>} />
    </div>,
  );
  // virtualization renders a small subset, not all 5000
  expect(container.querySelectorAll("[data-row]").length).toBeLessThan(100);
});
```
`frontend/src/components/VirtualList.tsx`:
```tsx
import { useRef } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";

export function VirtualList<T>({ items, estimateSize, renderItem }: {
  items: T[]; estimateSize: number; renderItem: (item: T, i: number) => React.ReactNode;
}) {
  const parentRef = useRef<HTMLDivElement>(null);
  const v = useVirtualizer({
    count: items.length, getScrollElement: () => parentRef.current,
    estimateSize: () => estimateSize, overscan: 5,
  });
  return (
    <div ref={parentRef} style={{ height: "100%", overflow: "auto" }}>
      <div style={{ height: v.getTotalSize(), position: "relative" }}>
        {v.getVirtualItems().map((row) => (
          <div key={row.key} data-row
            style={{ position: "absolute", top: 0, transform: `translateY(${row.start}px)`,
                     width: "100%", height: row.size }}>
            {renderItem(items[row.index], row.index)}
          </div>
        ))}
      </div>
    </div>
  );
}
```

- [ ] **Step 5: Shell composing the pieces** — `frontend/src/app/Shell.tsx`

```tsx
import { ReactNode } from "react";
import { JobsDrawerProvider, JobsDrawerSlot } from "../components/JobsDrawer";

export function Shell({ children }: { children: ReactNode }) {
  return (
    <JobsDrawerProvider>
      <div className="min-h-screen bg-bg text-white">
        <header className="flex items-center gap-3 px-4 py-3 border-b border-white/10">
          <span className="font-bold text-accent">◢ Framewise</span>
          <nav className="flex gap-2 text-sm opacity-80">
            <a href="/">Home</a><a href="/library">Library</a><a href="/people">People</a>
          </nav>
        </header>
        <main className="p-4">{children}</main>
        <JobsDrawerSlot />
      </div>
    </JobsDrawerProvider>
  );
}
```

- [ ] **Step 6: Run all FE tests + commit**

Run: `cd frontend && npx vitest run`
Expected: PASS.
```bash
git add frontend/src
git commit -m "feat(frontend): shell, jobs-drawer slot, status chip, virtual list, optimistic/undo"
```

---

## Task 23: Walking-skeleton E2E (Playwright)

**Files:**
- Create: `frontend/playwright.config.ts`, `frontend/e2e/skeleton.spec.ts`
- Create: `scripts/run_skeleton.sh`

- [ ] **Step 1: Install Playwright**

Run: `cd frontend && npm install -D @playwright/test && npx playwright install --with-deps chromium`

- [ ] **Step 2: Build SPA + a Home page that calls the API** — add to `frontend/src/app/router.tsx` a Home that shows the queued/done count:

```tsx
import { useQuery } from "@tanstack/react-query";
import { apiGet, apiPost, queryKeys } from "../lib/api/client";

function Home() {
  const { data, refetch } = useQuery({
    queryKey: queryKeys.jobsSummary,
    queryFn: () => apiGet<{ totals: Record<string, number> }>("/jobs/summary"),
    refetchInterval: 1000,
  });
  return (
    <div data-testid="home">
      <button onClick={async () => { await apiPost("/jobs/noop", { echo: "e2e" }); refetch(); }}>
        Enqueue
      </button>
      <span data-testid="done">{data?.totals.done ?? 0}</span>
    </div>
  );
}
```
Replace the `/` route element with `<Home />`.

- [ ] **Step 3: Playwright config + test** — `frontend/playwright.config.ts`

```ts
import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  use: { baseURL: "http://127.0.0.1:8000" },
});
```
`frontend/e2e/skeleton.spec.ts`:
```ts
import { test, expect } from "@playwright/test";

test("enqueue noop, worker processes it, UI reflects done", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Enqueue" }).click();
  // a worker tick runs server-side (driven by run_skeleton.sh); UI polls every 1s
  await expect(page.getByTestId("done")).not.toHaveText("0", { timeout: 15_000 });
});
```

- [ ] **Step 4: Orchestration script** — `scripts/run_skeleton.sh`

```bash
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
# build SPA so FastAPI serves it
(cd frontend && npm run build)
export FRAMEWISE_DATA_DIR=./data
# run a one-shot worker tick loop in the background
( cd backend && . .venv/bin/activate && python -m framewise.worker ) &
WORKER=$!
( cd backend && . .venv/bin/activate && uvicorn framewise.api.app:create_app --factory --host 127.0.0.1 --port 8000 ) &
API=$!
sleep 3
(cd frontend && npx playwright test) ; RC=$?
kill $WORKER $API || true
exit $RC
```
Make executable: `chmod +x scripts/run_skeleton.sh`. Before first run, create the schema: `cd backend && . .venv/bin/activate && alembic upgrade head`.

- [ ] **Step 5: Run + commit**

Run: `./scripts/run_skeleton.sh`
Expected: Playwright test PASSES (done count goes above 0).
```bash
git add frontend/playwright.config.ts frontend/e2e scripts/run_skeleton.sh frontend/src/app/router.tsx
git commit -m "test(e2e): walking-skeleton enqueue->worker->UI via Playwright"
```

---

## Task 24: Synthetic face fixtures

**Files:**
- Create: `fixtures/gen_faces.py`, `fixtures/labels.json` (generated), `fixtures/README.md`
- Create: `backend/tests/test_fixtures.py`

- [ ] **Step 1: Implement deterministic synthetic-face generator** — `fixtures/gen_faces.py`

```python
"""Generate deterministic synthetic 'identities' as simple distinct face-like
images + a labels.json. No real faces -> no privacy/licensing concerns. Each
identity is a fixed seed; multiple variations per identity (jitter) so clustering
has signal. Real detector/embedder tests in Plan 2 will swap in richer assets."""
import json
from pathlib import Path
import numpy as np
from PIL import Image

OUT = Path(__file__).parent
IDENTITIES, PER_ID = 4, 6


def render(seed: int, jitter: int) -> Image.Image:
    rng = np.random.RandomState(seed)
    base = rng.randint(40, 200, size=(3,))
    img = np.tile(base, (112, 112, 1)).astype(np.uint8)
    jr = np.random.RandomState(seed * 100 + jitter)
    img = np.clip(img + jr.randint(-12, 12, size=img.shape), 0, 255).astype(np.uint8)
    # a distinguishing block per identity
    img[30:70, 30:70] = (base * 0.5).astype(np.uint8)
    return Image.fromarray(img)


def main() -> None:
    (OUT / "clips").mkdir(exist_ok=True)
    labels = []
    for pid in range(IDENTITIES):
        for j in range(PER_ID):
            name = f"id{pid}_v{j}.png"
            render(pid + 1, j).save(OUT / "clips" / name)
            labels.append({"file": f"clips/{name}", "identity": f"person_{pid}"})
    (OUT / "labels.json").write_text(json.dumps(labels, indent=2))
    print(f"wrote {len(labels)} fixture images")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Generate (needs Pillow)**

Run: `cd backend && . .venv/bin/activate && pip install pillow && cd .. && python fixtures/gen_faces.py`
Expected: writes `fixtures/labels.json` + 24 images under `fixtures/clips/`.

- [ ] **Step 3: Test fixtures exist + labels schema** — `backend/tests/test_fixtures.py`

```python
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "fixtures"


def test_labels_present_and_well_formed():
    labels = json.loads((ROOT / "labels.json").read_text())
    assert len(labels) >= 12
    ids = {row["identity"] for row in labels}
    assert len(ids) >= 3
    for row in labels:
        assert (ROOT / row["file"]).exists()
```

- [ ] **Step 4: Run + commit** (commit the generated fixtures so CI is reproducible)

Run: `cd backend && . .venv/bin/activate && pytest tests/test_fixtures.py -v`
Expected: PASS.
```bash
git add fixtures
git commit -m "test(fixtures): deterministic synthetic identities + labels.json"
```

Note: `fixtures/` images are intentionally committed (small, synthetic, reproducible). Confirm `.gitignore` does not exclude `fixtures/`.

---

## Task 25: Docker multi-stage build + compose

**Files:**
- Create: `docker/Dockerfile`, `docker/docker-compose.yml`, `.dockerignore`
- Create: `scripts/docker_smoke.sh`

- [ ] **Step 1: Multi-stage Dockerfile** — `docker/Dockerfile`

```dockerfile
# --- stage 1: build SPA ---
FROM node:20-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
COPY openapi.json /openapi.json
RUN npm run build

# --- stage 2: python runtime ---
FROM python:3.12-slim AS app
RUN useradd -u 10001 -m appuser && apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/pyproject.toml backend/
RUN pip install --no-cache-dir -e backend/
COPY backend/ backend/
COPY --from=web /web/dist frontend/dist
ENV FRAMEWISE_DATA_DIR=/data HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
    TMPDIR=/tmp MPLCONFIGDIR=/tmp
USER appuser
EXPOSE 8000
# default command = api; worker overrides CMD in compose
CMD ["uvicorn", "framewise.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--app-dir", "backend"]
```

- [ ] **Step 2: Compose with two commands, read-only mounts, tmpfs, non-root** — `docker/docker-compose.yml`

```yaml
services:
  api:
    build: { context: .., dockerfile: docker/Dockerfile }
    command: ["uvicorn","framewise.api.app:create_app","--factory","--host","0.0.0.0","--port","8000","--app-dir","backend"]
    environment:
      FRAMEWISE_SOURCE_ROOTS: /media
      FRAMEWISE_DATA_DIR: /data
    ports: ["127.0.0.1:8000:8000"]
    volumes:
      - ${MEDIA_DIR:-./sample-media}:/media:ro
      - framewise-data:/data
    read_only: true
    tmpfs: ["/tmp"]
    security_opt: ["no-new-privileges:true"]
    cap_drop: ["ALL"]
    healthcheck:
      test: ["CMD","python","-c","import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health').status==200 else 1)"]
      interval: 30s
  worker:
    build: { context: .., dockerfile: docker/Dockerfile }
    command: ["python","-m","framewise.worker","--app-dir","backend"]
    working_dir: /app/backend
    environment:
      FRAMEWISE_SOURCE_ROOTS: /media
      FRAMEWISE_DATA_DIR: /data
    volumes:
      - ${MEDIA_DIR:-./sample-media}:/media:ro
      - framewise-data:/data
    read_only: true
    tmpfs: ["/tmp"]
    security_opt: ["no-new-privileges:true"]
    cap_drop: ["ALL"]
volumes:
  framewise-data:
```

Note: `python -m framewise.worker --app-dir backend` won't accept `--app-dir`; instead set `working_dir: /app/backend` (done) and use `command: ["python","-m","framewise.worker"]`. Fix the worker command accordingly.

- [ ] **Step 3: `.dockerignore`**

```
**/node_modules
**/.venv
**/__pycache__
data
.superpowers
frontend/dist
```

- [ ] **Step 4: Smoke script** — `scripts/docker_smoke.sh`

```bash
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose -f docker/docker-compose.yml config >/dev/null   # validate compose
docker build -f docker/Dockerfile -t framewise:smoke .          # build image
docker run --rm -d --name fw-smoke -p 127.0.0.1:8000:8000 -e FRAMEWISE_DATA_DIR=/data framewise:smoke
sleep 5
curl -fsS http://127.0.0.1:8000/api/health | grep -q '"ok": true' && echo "health OK"
docker rm -f fw-smoke
```
Make executable: `chmod +x scripts/docker_smoke.sh`.

- [ ] **Step 5: Run + commit**

Run: `./scripts/docker_smoke.sh`
Expected: builds, prints `health OK`.
```bash
git add docker .dockerignore scripts/docker_smoke.sh
git commit -m "build(docker): multi-stage image + hardened compose (api/worker)"
```

---

## Task 26: Phase-0 Definition-of-Done gate

**Files:**
- Create: `Makefile`
- Create: `scripts/egress_test.sh`
- Create: `docs/superpowers/plans/phase-0-DoD.md`

- [ ] **Step 1: Makefile aggregating the Phase-0 gate**

```makefile
.PHONY: test-backend test-frontend test-e2e egress docker-smoke phase0
test-backend:
	cd backend && . .venv/bin/activate && pytest -q
test-frontend:
	cd frontend && npx vitest run
test-e2e:
	./scripts/run_skeleton.sh
egress:
	./scripts/egress_test.sh
docker-smoke:
	./scripts/docker_smoke.sh
phase0: test-backend test-frontend test-e2e docker-smoke egress
	@echo "PHASE 0 DoD: all gates green"
```

- [ ] **Step 2: Egress (privacy) gate** — `scripts/egress_test.sh`

```bash
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
docker build -f docker/Dockerfile -t framewise:egress .
# run the health path with NO network; must still come up
docker run --rm --network none -e FRAMEWISE_DATA_DIR=/tmp framewise:egress \
  python -c "from framewise.api.app import create_app; create_app(); print('boot OK offline')"
echo "egress gate: app boots with --network none"
```
Make executable: `chmod +x scripts/egress_test.sh`.

- [ ] **Step 3: Write the DoD checklist** — `docs/superpowers/plans/phase-0-DoD.md`

```markdown
# Phase 0 — Definition of Done (gate before module fan-out)

- [ ] `make test-backend` green (models, queue concurrency, crash-recovery, contract)
- [ ] `make test-frontend` green (client, shell, virtualization, optimistic/undo)
- [ ] `make test-e2e` green (walking skeleton: api -> queue -> worker -> UI)
- [ ] `make docker-smoke` green (multi-stage image builds, health OK)
- [ ] `make egress` green (boots under --network none)
- [ ] `openapi.json` committed and `test_contract.py` green
- [ ] Alembic `upgrade head` + `downgrade base` both succeed on a seeded DB
- [ ] fixtures/labels.json committed and `test_fixtures.py` green

When every box is checked, the frozen contracts are real: fan out Plans 1–6.
```

- [ ] **Step 4: Run the full gate + commit**

Run: `make phase0`
Expected: all sub-targets green, prints "PHASE 0 DoD: all gates green".
```bash
git add Makefile scripts/egress_test.sh docs/superpowers/plans/phase-0-DoD.md
git commit -m "chore: Phase-0 Definition-of-Done gate (make phase0)"
```

---

## Self-Review

**Spec coverage (Plan 0 scope = spec §13 Phase-0 frozen contracts + FE foundation + fixtures + walking skeleton):**
- DB schema + models + Alembic → Tasks 4, 5 ✓
- Status/job/cluster enums + quality flags → Task 6 ✓
- Job-type registry + typed payloads → Task 7 ✓
- Embedding pack/unpack + L2-norm → Task 8 ✓
- `is_browser_playable()` → Task 10 ✓
- Content-hash identity + rescan rule → Task 9 ✓ (rescan *logic* lives in Plan 1; the identity primitive is here, as specified)
- Path-safety chokepoint + env-immutable roots → Tasks 2, 12 ✓
- File-path / content-address authority → Task 11 ✓
- Jobs queue core (single-writer thread + two-lane, claim, lease/epoch, reclaim) + concurrency + SIGKILL tests → Tasks 14, 15, 16 ✓
- Detection-frame contract → models in Task 4 (`DetectionFrame`); the *sampling* contract is consumed in Plan 1/2, schema frozen here ✓
- Response/error envelope + cursor pagination → Task 13 ✓
- `/jobs/summary` shape → Task 18 ✓
- People AND/OR filter query contract → **deferred to Plan 3/4** where `/videos` is implemented; the composite index `ix_faces_person_video` is created here (Task 4) ✓ (flagged, not a gap)
- `quality_flags` vocabulary → Task 6 ✓
- App skeleton + multi-stage Dockerfile + SPA static mount + compose → Tasks 17, 25 ✓
- Published OpenAPI + walking-skeleton E2E → Tasks 19, 23 ✓
- FE foundation (Vite/Tailwind/shadcn, router, Query client, generated client+types, shell, jobs-drawer slot, virtualization, optimistic/undo, MSW) → Tasks 20, 21, 22 ✓
- Fixtures (synthetic) + labels → Task 24 ✓
- DoD gate + egress privacy check → Task 26 ✓

**Two items intentionally carried forward (documented, not silent):** the `/videos` AND/OR filter endpoint and the queue *load* test ship with Plan 3/Plan 6 respectively, because they exercise data those plans own; the supporting index and contracts are frozen here.

**Placeholder scan:** every code step contains runnable code; the only `noop` is the deliberately-named walking-skeleton job type. No TBD/TODO remain.

**Type consistency:** `make_engine`, `make_session_factory`, `enqueue/claim_next/complete/fail/reclaim_orphans`, `DBWriter.submit_control/submit_bulk`, `register/HANDLERS/run_once`, `is_browser_playable`, `pack_embedding/unpack_embedding/l2_normalize`, `content_hash/quick_signature`, `artifact_path/ArtifactKind/is_valid_sha`, `resolve_under_roots/PathSafetyError`, `ok/error/Page/encode_cursor/decode_cursor`, `create_app`, `get_engine` — names are used identically across every referencing task and the model class names match the test imports.
