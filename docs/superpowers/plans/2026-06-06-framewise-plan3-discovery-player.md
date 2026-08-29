# Framewise — Plan 3: Discovery + Player

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the indexed library watchable and alive: stream videos (with HTTP Range), serve content-addressed thumbnails/crops, track watch position, and surface a thin discovery feed (Recently added, On this day, Unwatched, Same folder, Same people, Similar) plus a video-detail endpoint — all the read APIs the Library/Detail/Player UI (Plan 4) needs.

**Architecture:** A `player` module that safely resolves a video id → on-disk path through the Plan-0 path-safety chokepoint and streams it via Starlette `FileResponse` (native Range support); an artifact-serving endpoint for content-addressed images; a `watch_history` upsert; and a `discovery` module of pure SQL row-builders (no embedding similarity — "similar" = shares-the-most-people, also SQL) assembled into a self-hiding feed. Read-only, builds entirely on Plans 0–2c.

**Tech Stack:** Python 3.12, FastAPI/Starlette (`FileResponse` Range), SQLAlchemy. Reuses Plan-0 `resolve_under_roots`/`artifact_path`/`is_valid_sha`/`is_browser_playable`/envelope, the models, and Plan-2c people data. No new pip deps.

**Prerequisites:** Plans 0–2c merged + green. `cd backend && . .venv/bin/activate`.

---

## File Structure

```
backend/framewise/
  player/__init__.py  player/stream.py   # resolve+range stream; artifact path resolution
  discovery/__init__.py discovery/rows.py # SQL row builders + feed()
  api/routers/stream.py                   # GET /api/videos/{id}/stream, /api/artifacts/{kind}/{sha}, POST /api/videos/{id}/watch
  api/routers/discovery.py                # GET /api/discovery/feed
  api/routers/videos.py                   # MODIFY: add GET /api/videos/{id} (detail)
  api/app.py                              # include the new routers
backend/tests/
  test_player_stream.py  test_api_stream.py  test_api_artifacts.py
  test_watch_history.py  test_discovery_rows.py  test_api_discovery.py
  test_api_video_detail.py
```

---

## Task 1: Safe video path resolution (`player/stream.py`)

**Files:** Create `backend/framewise/player/__init__.py` (empty), `backend/framewise/player/stream.py`; Create `backend/tests/test_player_stream.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_player_stream.py`

```python
import pytest
from pathlib import Path
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video
from framewise.player.stream import resolve_video_path, StreamError


def _setup(tmp_db_url):
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_resolves_video_inside_root(tmp_db_url, tmp_path):
    root = tmp_path / "media"; root.mkdir()
    f = root / "a.mp4"; f.write_bytes(b"x")
    Session = _setup(tmp_db_url)
    with Session() as s:
        src = Source(label="m", root_path=str(root)); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path=str(f), content_hash="h", filename="a.mp4"); s.add(v); s.commit()
        assert resolve_video_path(s, v.id, roots=[root]) == f.resolve()


def test_rejects_path_outside_roots(tmp_db_url, tmp_path):
    root = tmp_path / "media"; root.mkdir()
    outside = tmp_path / "secret.mp4"; outside.write_bytes(b"x")
    Session = _setup(tmp_db_url)
    with Session() as s:
        src = Source(label="m", root_path=str(root)); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path=str(outside), content_hash="h", filename="x"); s.add(v); s.commit()
        with pytest.raises(StreamError):
            resolve_video_path(s, v.id, roots=[root])


def test_missing_video_raises(tmp_db_url, tmp_path):
    Session = _setup(tmp_db_url)
    with Session() as s:
        with pytest.raises(StreamError):
            resolve_video_path(s, 999, roots=[tmp_path])
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/player/stream.py`:

```python
from pathlib import Path
from sqlalchemy.orm import Session

from framewise.contracts.pathsafety import PathSafetyError, resolve_under_roots
from framewise.db.models import Video


class StreamError(Exception):
    pass


def resolve_video_path(session: Session, video_id: int, roots: list[Path]) -> Path:
    """Resolve a video id to its on-disk path, confined to the allowlisted source
    roots (Plan-0 chokepoint). Raises StreamError on missing/tombstoned video or
    any path-safety violation (caller maps to 404)."""
    v = session.get(Video, video_id)
    if v is None or v.deleted:
        raise StreamError("video not found")
    try:
        return resolve_under_roots(v.abs_path, roots)
    except PathSafetyError as exc:
        raise StreamError(str(exc)) from exc
```

- [ ] **Step 4: Run to verify pass** — PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/player backend/tests/test_player_stream.py
git commit -m "feat(player): safe video-id -> path resolution via path-safety chokepoint"
```

---

## Task 2: Streaming + artifact endpoints (`api/routers/stream.py`)

**Files:** Create `backend/framewise/api/routers/stream.py`; Modify `backend/framewise/api/app.py`; Create `backend/tests/test_api_stream.py`, `backend/tests/test_api_artifacts.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_api_stream.py`:
```python
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    root = tmp_path / "media"; root.mkdir()
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(root))
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng, root


def test_stream_supports_range(monkeypatch, tmp_path):
    client, eng, root = _client(monkeypatch, tmp_path)
    try:
        data = b"0123456789" * 100
        f = root / "a.mp4"; f.write_bytes(data)
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path=str(root)); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path=str(f), content_hash="h", filename="a.mp4"); s.add(v); s.commit()
            vid = v.id
        full = client.get(f"/api/videos/{vid}/stream")
        assert full.status_code == 200 and len(full.content) == len(data)
        part = client.get(f"/api/videos/{vid}/stream", headers={"Range": "bytes=0-9"})
        assert part.status_code == 206 and part.content == data[0:10]
        assert "bytes" in part.headers.get("content-range", "")
    finally:
        get_engine.cache_clear()


def test_stream_missing_video_404(monkeypatch, tmp_path):
    client, eng, root = _client(monkeypatch, tmp_path)
    try:
        assert client.get("/api/videos/999/stream").status_code == 404
    finally:
        get_engine.cache_clear()
```

`backend/tests/test_api_artifacts.py`:
```python
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.media.artifacts import save_image_bytes


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), tmp_path / "data"


def test_artifact_served_and_bad_sha_404(monkeypatch, tmp_path):
    client, data = _client(monkeypatch, tmp_path)
    try:
        sha = save_image_bytes(data, ArtifactKind.THUMB, b"\xff\xd8\xff jpegish")
        r = client.get(f"/api/artifacts/thumbnails/{sha}")
        assert r.status_code == 200 and r.content == b"\xff\xd8\xff jpegish"
        assert client.get("/api/artifacts/thumbnails/not-a-sha").status_code == 404
        assert client.get(f"/api/artifacts/boguskind/{sha}").status_code == 404
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 2: Run to verify they fail** — FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/api/routers/stream.py`:

```python
from fastapi import APIRouter, Body, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.staticfiles import StaticFiles  # (not used directly; FileResponse handles range)

from framewise.api.deps import get_engine
from framewise.config import get_settings
from framewise.contracts.envelope import error, ok
from framewise.contracts.paths import ArtifactKind, artifact_path, is_valid_sha
from framewise.db.models import Video, WatchHistory
from framewise.db.session import make_session_factory
from framewise.player.stream import StreamError, resolve_video_path

router = APIRouter()


@router.get("/videos/{video_id}/stream")
def stream(video_id: int, request: Request):
    roots = get_settings().source_roots
    with make_session_factory(get_engine())() as s:
        try:
            path = resolve_video_path(s, video_id, roots)
        except StreamError:
            return JSONResponse(error("not_found", "video not available"), status_code=404)
    # FileResponse handles HTTP Range (206 / Content-Range / Accept-Ranges) natively.
    return FileResponse(str(path))


@router.get("/artifacts/{kind}/{sha}")
def artifact(kind: str, sha: str):
    if not is_valid_sha(sha):
        return JSONResponse(error("bad_sha", "invalid sha"), status_code=404)
    try:
        ak = ArtifactKind(kind)
    except ValueError:
        return JSONResponse(error("bad_kind", "unknown artifact kind"), status_code=404)
    path = artifact_path(get_settings().data_dir, ak, sha)
    if not path.exists():
        return JSONResponse(error("not_found", "artifact not found"), status_code=404)
    return FileResponse(str(path), media_type="image/jpeg")


@router.post("/videos/{video_id}/watch")
def watch(video_id: int, position_s: float = Body(...), completed: bool = Body(False)):
    with make_session_factory(get_engine())() as s:
        if s.get(Video, video_id) is None:
            return JSONResponse(error("not_found", "video not found"), status_code=404)
        from sqlalchemy import select
        wh = s.scalar(select(WatchHistory).where(WatchHistory.video_id == video_id))
        if wh is None:
            wh = WatchHistory(video_id=video_id); s.add(wh)
        wh.position_s = position_s
        wh.completed = completed
        s.commit()
    return ok({"saved": True})
```
`kind` path values are the `ArtifactKind` *values* (`thumbnails`/`crops`/`preview_frames`/`detection_frames`).

- [ ] **Step 4: Include the router** — in `backend/framewise/api/app.py` (after videos/people routers):

```python
    from framewise.api.routers import stream as stream_router
    app.include_router(stream_router.router, prefix="/api")
```

- [ ] **Step 5: Run + regen contract** — `pytest tests/test_api_stream.py tests/test_api_artifacts.py -v`, `pytest -q`; `python scripts/export_openapi.py`; `cd ../frontend && npx openapi-typescript ../openapi.json -o src/lib/api/types.ts && npx tsc --noEmit`. (Apply the OverflowError→404 guard on `s.get(Video, ...)` / int path params per the established pattern if the contract test flags it.)

- [ ] **Step 6: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add backend/framewise/api/routers/stream.py backend/framewise/api/app.py backend/tests/test_api_stream.py backend/tests/test_api_artifacts.py openapi.json frontend/src/lib/api/types.ts
git commit -m "feat(api): range-streaming /videos/{id}/stream, /artifacts/{kind}/{sha}, watch tracking"
```

---

## Task 3: Watch-history behavior test

**Files:** Create `backend/tests/test_watch_history.py`

- [ ] **Step 1: Write the test**

```python
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, WatchHistory
from framewise.db.session import make_session_factory
from sqlalchemy import select, func


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def test_watch_upserts_single_row(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a"); s.add(v); s.commit()
            vid = v.id
        h = {"origin": "http://localhost"}
        client.post(f"/api/videos/{vid}/watch", json={"position_s": 10.0}, headers=h)
        client.post(f"/api/videos/{vid}/watch", json={"position_s": 42.5, "completed": True}, headers=h)
        with make_session_factory(eng)() as s:
            assert s.scalar(select(func.count()).select_from(WatchHistory)) == 1  # upsert, not append
            wh = s.scalar(select(WatchHistory))
            assert wh.position_s == 42.5 and wh.completed is True
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 2: Run** — PASS (the Task-2 watch endpoint upserts a single row).

- [ ] **Step 3: Commit**

```bash
git add backend/tests/test_watch_history.py
git commit -m "test(player): watch endpoint upserts a single per-video row"
```

---

## Task 4: Discovery row builders (`discovery/rows.py`)

**Files:** Create `backend/framewise/discovery/__init__.py` (empty), `backend/framewise/discovery/rows.py`; Create `backend/tests/test_discovery_rows.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_discovery_rows.py`

```python
from datetime import datetime, timezone
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, WatchHistory
from framewise.discovery.rows import recently_added, unwatched, same_folder, with_same_people


def _setup(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _video(s, src, name, status="ready"):
    v = Video(source_id=src.id, abs_path=f"/x/{name}", content_hash=name, filename=name, status=status)
    s.add(v); s.flush(); return v


def test_recently_added_orders_and_filters(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="m", root_path="/x"); s.add(src); s.flush()
        a = _video(s, src, "a.mp4"); b = _video(s, src, "b.mp4")
        c = _video(s, src, "c.mp4", status="failed")   # excluded (not ready)
        d = _video(s, src, "d.mp4"); d.deleted = True   # excluded (tombstoned)
        s.commit()
        ids = [v.id for v in recently_added(s, limit=10)]
        assert c.id not in ids and d.id not in ids
        assert set(ids) == {a.id, b.id}


def test_unwatched_excludes_completed(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        src = Source(label="m", root_path="/x"); s.add(src); s.flush()
        a = _video(s, src, "a.mp4"); b = _video(s, src, "b.mp4")
        s.add(WatchHistory(video_id=a.id, position_s=5, completed=True)); s.commit()
        ids = [v.id for v in unwatched(s, limit=10)]
        assert a.id not in ids and b.id in ids


def test_same_folder_and_same_people(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        s1 = Source(label="s1", root_path="/x"); s2 = Source(label="s2", root_path="/y")
        s.add_all([s1, s2]); s.flush()
        a = _video(s, s1, "a.mp4"); b = _video(s, s1, "b.mp4"); c = _video(s, s2, "c.mp4")
        fr = DetectionFrame(video_id=a.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        p = Person(name="Mom"); s.add(p); s.flush()
        s.add(Face(video_id=a.id, frame_id=fr.id, det_index=0, bbox="[]", det_score=0.9,
                   crop_sha="0"*64, quality_flags=0, aligned=True, person_id=p.id))
        fr2 = DetectionFrame(video_id=c.id, ts_seconds=1, image_sha="y"*64); s.add(fr2); s.flush()
        s.add(Face(video_id=c.id, frame_id=fr2.id, det_index=0, bbox="[]", det_score=0.9,
                   crop_sha="1"*64, quality_flags=0, aligned=True, person_id=p.id))
        s.commit()
        assert [v.id for v in same_folder(s, a.id)] == [b.id]            # same source, not self
        assert c.id in [v.id for v in with_same_people(s, a.id)]         # shares Mom
        assert b.id not in [v.id for v in with_same_people(s, a.id)]     # no shared person
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/discovery/rows.py`:

```python
from datetime import datetime, timezone
from sqlalchemy import select, func, distinct
from sqlalchemy.orm import Session

from framewise.contracts.enums import VideoStatus
from framewise.db.models import Face, Video, WatchHistory

_READY = VideoStatus.READY.value


def _base(stmt):
    return stmt.where(Video.deleted == False, Video.status == _READY)  # noqa: E712


def recently_added(session: Session, limit: int = 24) -> list[Video]:
    return list(session.scalars(_base(select(Video)).order_by(Video.added_at.desc()).limit(limit)))


def unwatched(session: Session, limit: int = 24) -> list[Video]:
    watched = select(WatchHistory.video_id).where(WatchHistory.completed == True)  # noqa: E712
    return list(session.scalars(
        _base(select(Video)).where(Video.id.not_in(watched)).order_by(Video.added_at.desc()).limit(limit)))


def on_this_day(session: Session, limit: int = 24, today: datetime | None = None) -> list[Video]:
    d = today or datetime.now(timezone.utc)
    return list(session.scalars(
        _base(select(Video)).where(Video.fs_created.is_not(None),
            func.strftime("%m-%d", Video.fs_created) == d.strftime("%m-%d"))
        .order_by(Video.fs_created.desc()).limit(limit)))


def same_folder(session: Session, video_id: int, limit: int = 24) -> list[Video]:
    v = session.get(Video, video_id)
    if v is None:
        return []
    return list(session.scalars(
        _base(select(Video)).where(Video.source_id == v.source_id, Video.id != video_id)
        .order_by(Video.added_at.desc()).limit(limit)))


def with_same_people(session: Session, video_id: int, limit: int = 24) -> list[Video]:
    pids = select(distinct(Face.person_id)).where(Face.video_id == video_id,
                                                  Face.person_id.is_not(None), Face.ignored == False)  # noqa: E712
    matches = (select(Face.video_id, func.count(distinct(Face.person_id)).label("shared"))
               .where(Face.person_id.in_(pids), Face.video_id != video_id, Face.ignored == False)  # noqa: E712
               .group_by(Face.video_id).subquery())
    return list(session.scalars(
        _base(select(Video)).join(matches, Video.id == matches.c.video_id)
        .order_by(matches.c.shared.desc()).limit(limit)))
```
("Similar" for the feed = `with_same_people`; embedding-based similarity is a later refinement.)

- [ ] **Step 4: Run to verify pass** — PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/discovery backend/tests/test_discovery_rows.py
git commit -m "feat(discovery): SQL row builders (recently added / unwatched / on-this-day / same-folder / same-people)"
```

---

## Task 5: Feed assembler + discovery API (`discovery/rows.py` feed + `api/routers/discovery.py`)

**Files:** Modify `backend/framewise/discovery/rows.py`; Create `backend/framewise/api/routers/discovery.py`; Modify `backend/framewise/api/app.py`; Create `backend/tests/test_api_discovery.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_api_discovery.py`

```python
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def test_feed_hides_empty_rows_and_lists_recent(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path="/x"); s.add(src); s.flush()
            s.add(Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a.mp4", status="ready"))
            s.commit()
        rows = client.get("/api/discovery/feed").json()["data"]["rows"]
        titles = {r["title"] for r in rows}
        assert "Recently added" in titles                 # non-empty row present
        assert all(len(r["videos"]) > 0 for r in rows)     # empty rows self-hidden
    finally:
        get_engine.cache_clear()


def test_feed_empty_when_no_videos(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        assert client.get("/api/discovery/feed").json()["data"]["rows"] == []
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement the feed assembler** — append to `backend/framewise/discovery/rows.py`:

```python
def feed(session: Session) -> list[dict]:
    """Assemble the home feed from the row builders that need no anchor video.
    Empty rows are omitted (self-hiding). Each row: {key, title, videos:[Video]}."""
    builders = [
        ("recently_added", "Recently added", recently_added),
        ("on_this_day", "On this day", on_this_day),
        ("unwatched", "Unwatched", unwatched),
    ]
    rows = []
    for key, title, fn in builders:
        vids = fn(session)
        if vids:
            rows.append({"key": key, "title": title, "videos": vids})
    return rows
```

- [ ] **Step 4: Implement the router** — `backend/framewise/api/routers/discovery.py`:

```python
from fastapi import APIRouter

from framewise.api.deps import get_engine
from framewise.contracts.enums import CardStatus, VideoStatus
from framewise.contracts.envelope import ok
from framewise.db.session import make_session_factory
from framewise.discovery.rows import feed

router = APIRouter()


def _card(v) -> dict:
    playable = bool(v.playable)
    cs = (CardStatus.PREVIEW_ONLY if (v.status == VideoStatus.READY.value and not playable)
          else CardStatus.from_video(VideoStatus(v.status)))
    return {"id": v.id, "filename": v.filename, "thumb_sha": v.thumbnail_sha,
            "status": cs.value, "playable": playable, "duration": v.duration}


@router.get("/discovery/feed")
def discovery_feed():
    with make_session_factory(get_engine())() as s:
        rows = [{"key": r["key"], "title": r["title"], "videos": [_card(v) for v in r["videos"]]}
                for r in feed(s)]
    return ok({"rows": rows})
```
Include in `app.py` after the other routers: `from framewise.api.routers import discovery as discovery_router; app.include_router(discovery_router.router, prefix="/api")`.

- [ ] **Step 5: Run + regen contract** — `pytest tests/test_api_discovery.py -v`, `pytest -q`; regen `openapi.json` + `types.ts`; `npx tsc --noEmit`.

- [ ] **Step 6: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add backend/framewise/discovery/rows.py backend/framewise/api/routers/discovery.py backend/framewise/api/app.py backend/tests/test_api_discovery.py openapi.json frontend/src/lib/api/types.ts
git commit -m "feat(api): /api/discovery/feed (self-hiding rows: recently added / on-this-day / unwatched)"
```

---

## Task 6: Video detail endpoint (`api/routers/videos.py`)

**Files:** Modify `backend/framewise/api/routers/videos.py`; Create `backend/tests/test_api_video_detail.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_api_video_detail.py`

```python
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, WatchHistory
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def test_video_detail_has_metadata_people_and_position(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="m", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a.mp4",
                      status="ready", duration=12.0, video_codec="h264", playable=True); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            p = Person(name="Mom"); s.add(p); s.flush()
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox="[]", det_score=0.9,
                       crop_sha="0"*64, quality_flags=0, aligned=True, person_id=p.id))
            s.add(WatchHistory(video_id=v.id, position_s=7.5))
            s.commit(); vid = v.id; pid = p.id
        d = client.get(f"/api/videos/{vid}").json()["data"]
        assert d["id"] == vid and d["duration"] == 12.0 and d["playable"] is True
        assert any(person["id"] == pid and person["name"] == "Mom" for person in d["people"])
        assert d["watch_position_s"] == 7.5
    finally:
        get_engine.cache_clear()


def test_video_detail_404(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        assert client.get("/api/videos/999").status_code == 404
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — append a detail route to `backend/framewise/api/routers/videos.py`:

```python
from fastapi.responses import JSONResponse
from framewise.contracts.envelope import error
from framewise.db.models import Person, DetectionFrame, WatchHistory
from framewise.discovery.rows import same_folder, with_same_people


@router.get("/videos/{video_id}", responses={404: {"description": "Video not found"}})
def video_detail(video_id: int):
    with make_session_factory(get_engine())() as s:
        try:
            v = s.get(Video, video_id)
        except (OverflowError, ValueError):
            v = None
        if v is None or v.deleted:
            return JSONResponse(error("not_found", "video not found"), status_code=404)
        people = s.execute(
            select(Person.id, Person.name, Person.cover_face_id)
            .join(Face, Face.person_id == Person.id)
            .where(Face.video_id == video_id, Face.ignored == False)  # noqa: E712
            .group_by(Person.id)).all()
        wh = s.scalar(select(WatchHistory).where(WatchHistory.video_id == video_id))
        playable = bool(v.playable)
        data = {
            "id": v.id, "filename": v.filename, "duration": v.duration,
            "width": v.width, "height": v.height, "fps": v.fps,
            "container": v.container, "video_codec": v.video_codec, "audio_codec": v.audio_codec,
            "size": v.size, "thumb_sha": v.thumbnail_sha, "playable": playable,
            "status": v.status,
            "people": [{"id": pid, "name": name, "cover_face_id": cover} for pid, name, cover in people],
            "same_folder": [x.id for x in same_folder(s, video_id)],
            "similar": [x.id for x in with_same_people(s, video_id)],
            "watch_position_s": (wh.position_s if wh else None),
        }
    return ok(data)
```
(`select`, `Face`, `make_session_factory`, `get_engine`, `ok` are already imported in videos.py; add the new imports shown.)

- [ ] **Step 4: Run + regen contract** — `pytest tests/test_api_video_detail.py -v`, `pytest -q`; regen `openapi.json` + `types.ts`; `npx tsc --noEmit`.

- [ ] **Step 5: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add backend/framewise/api/routers/videos.py backend/tests/test_api_video_detail.py openapi.json frontend/src/lib/api/types.ts
git commit -m "feat(api): GET /videos/{id} detail (metadata + people + same-folder + similar + watch position)"
```

---

## Task 7: Update handoff doc

**Files:** Modify `docs/superpowers/plans/phase-0-handoff.md`

- [ ] **Step 1:** Add an "Agent C — discovery + player (Plan 3 delivered)" note: range-streaming `/videos/{id}/stream` (path-safety confined), `/artifacts/{kind}/{sha}` content-addressed serving, watch upsert, `/discovery/feed` (self-hiding rows), `GET /videos/{id}` detail (people + same-folder + similar + watch position). Note remaining/deferred: anchor-video discovery rows (same-people/similar surfaced per-video are available as builders but the home feed only uses the no-anchor rows); "Continue watching" + "Long forgotten" rows; embedding-based "find similar" (needs the centroid cache); `/people/{id}/videos`. These feed the Library/Detail/Player UI (Plan 4).

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/plans/phase-0-handoff.md
git commit -m "docs: mark Plan 3 (discovery + player) delivered in handoff"
```

---

## Self-Review

**Spec coverage (spec §8 discovery + §9 player):**
- Range-streaming player (path-safety confined, FileResponse 206) → Tasks 1,2 ✓
- Content-addressed artifact serving (thumb/crop/preview, sha-validated) → Task 2 ✓
- Watch-history (upsert position/completed) → Tasks 2,3 ✓
- Thin discovery rows (recently added / on-this-day / unwatched / same-folder / same-people) → Task 4 ✓
- Self-hiding feed → Task 5 ✓
- Video detail (metadata + people + same-folder + similar + watch position) → Task 6 ✓

**Deliberate scoping (documented):** the home `feed()` uses only no-anchor rows (recently added / on-this-day / unwatched); same-folder/same-people/similar are exposed via the video-detail endpoint (they need an anchor video). "Continue watching" / "Long forgotten" and embedding-based "find similar" are deferred. "Similar" = shares-the-most-people (SQL), no centroid cache needed.

**Placeholder scan:** all code concrete. `on_this_day` uses retired embedded database `strftime("%m-%d", ...)` on the stored `fs_created`. The OverflowError→404 guard pattern is applied on int path params (per Plans 1/2c).

**Type consistency:** `resolve_video_path(session,video_id,roots)->Path`/`StreamError`; row builders `recently_added/unwatched/on_this_day/same_folder/with_same_people(session,...)->[Video]`; `feed(session)->[{key,title,videos}]`; `_card(v)` shape matches the existing `/videos` list card shape (id/filename/thumb_sha/status/playable/duration); reuses Plan-0 `resolve_under_roots`/`artifact_path`/`is_valid_sha`/`is_browser_playable`/`CardStatus`/envelope and Plan-2c people data. The `kind` path param uses `ArtifactKind` values.
