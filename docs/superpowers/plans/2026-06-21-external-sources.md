# External Sources (Immich-style) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use `- [ ]` checkboxes.

**Goal:** Let users register **any absolute, in-container path** (a local bind-mount or a host/Docker-mounted SMB share) as a video source — exactly the Immich "external library" model — instead of only sub-paths under `FRAMEWISE_SOURCE_ROOTS`.

**Architecture (Immich-exact, kept simple):** The app never mounts SMB itself — mounting is a deploy-time concern (Docker bind-mounts / CIFS volume driver); the container stays unprivileged. The app just registers accessible paths, and the **registered sources themselves become the file-serving allowlist** (Immich's "import paths"). No new DB columns, no migration, no credentials in the app.

**Tech Stack:** Backend — Python 3.12, FastAPI, SQLAlchemy, pytest. Frontend — React/TS, vitest. Docker — compose.

## Global Constraints
- **No privileged container, no `cifs-utils`, no in-app SMB mounting, no credential storage.** Mounting is done in `docker-compose` (host bind / CIFS volume).
- **Security (load-bearing):** file serving must stay confined. After dropping the `FRAMEWISE_SOURCE_ROOTS` registration check, the serving allowlist becomes the set of **registered `Source.root_path`s**. Keep `resolve_under_roots` (realpath containment + final-component symlink rejection) intact.
- **Data-loss safety (load-bearing — ties to the prior synchronous-purge incident):** an offline/unreadable/empty source mount must **never tombstone** the library. A populated source that yields zero files is treated as "unavailable", not "everything deleted."
- **No schema change:** `Source.status` is a free string; add the value `"unavailable"`. No migration.
- Branch: `feat/external-sources` (stacked on `feat/photo-review-refinement`). Conventional Commits, NO `Co-Authored-By`/AI footers. Backend tests from `backend/` with the venv; lint `uvx ruff check --select F`. No full-suite gate (legacy top-level tests have pre-existing env failures — run the targeted files).
- **Out of scope (Immich has them, deferred to avoid over-engineering):** exclusion glob patterns, scheduled cron scans, in-app SMB mounting/credentials. Manual scan/rescan already exists.

## Key current-state facts (grounding)
- `Source(id,label,root_path,type="local",status="idle",last_scanned_at)` — `db/models.py:18-26`. `root_path` already stores an absolute realpath.
- `sources/service.py:_validate_sub_path` (24-55) accepts absolute paths but **rejects anything not inside `roots`** — this is the restriction to drop. `add_source` (58-64) stores `str(real)`.
- Serving: `api/routers/stream.py:stream` passes `get_settings().source_roots` to `player/stream.py:resolve_video_path(session, video_id, roots)` → `contracts/pathsafety.py:resolve_under_roots` (realpath containment + symlink guard). Artifacts are content-addressed (no traversal risk) — leave alone.
- `media/handlers.py:scan_source` (71-99): `discover_videos(Path(src.root_path))` (`sources/walk.py`, rglob by extension, no symlink follow) → `upsert_video` → `tombstone_missing(s, src.id, seen)`. **No availability guard** before tombstoning.
- FE: `app/Settings.tsx` add-source form posts `{sub_path,label}` via `client.ts:addSource` / `hooks/queries/sources.ts:useAddSource`; lists sources with `root_path · status`.
- Docker: `docker/docker-compose.yml` runs **separate** `api` + `worker` services, both mount `${MEDIA_DIR}:/media:ro` + `framewise-data:/data`, both set `FRAMEWISE_SOURCE_ROOTS=/media`, run as non-root `appuser`, `cap_drop: ALL`, `read_only: true`.

---

## Task 1 (BE): Accept any accessible absolute path; serve against registered sources

**Files:** Modify `backend/framewise/sources/service.py`, `backend/framewise/api/routers/stream.py`; Tests `backend/tests/test_sources_external.py`.

**Interfaces — Produces:** `add_source` accepts an absolute path anywhere the process can read (validate exists+dir+readable; no roots-containment for absolute paths); `/videos/{id}/stream` confines serving to registered `Source.root_path`s.

- [ ] **Step 1: Write failing tests** — `backend/tests/test_sources_external.py` (use the `_client(monkeypatch, tmp_path)` pattern from `tests/test_sources_api.py`; set `FRAMEWISE_SOURCE_ROOTS` to some dir, then add a source at an absolute path OUTSIDE it):
```python
# (a) add an absolute source path OUTSIDE the configured roots → 200 (was 400 before)
#     mkdir a tmp dir NOT under FRAMEWISE_SOURCE_ROOTS; POST /api/sources {sub_path: str(that_dir), label:"Ext"} → 200,
#     and GET /api/sources shows root_path == realpath(that_dir).
# (b) add a non-existent absolute path → 400 invalid_source.
# (c) add an absolute path that is a FILE (not a dir) → 400.
```
Also a serving-guard unit test in the same file (call the lib directly):
```python
# resolve_video_path: a Video whose abs_path is under a REGISTERED source root resolves;
# a Video whose abs_path is outside every registered source root raises StreamError.
# (Build a Source row + Video row in a retired embedded database session; pass roots=[Path(src.root_path)].)
```

- [ ] **Step 2: Run → fail** — `cd backend && . .venv/bin/activate && pytest tests/test_sources_external.py -v`.

- [ ] **Step 3: Loosen `_validate_sub_path`** in `sources/service.py` — accept absolute paths anywhere readable; keep relative-under-roots for back-compat:
```python
import os
# rename kept for callers; behaviour: absolute → as-is, relative → under roots
def _validate_sub_path(sub_path: str, roots: list[Path]) -> Path:
    s = (sub_path or "").strip()
    if not s:
        raise SourceError("path is required")
    p = Path(s)
    if p.is_absolute():
        candidates = [p.resolve()]
    elif roots:
        candidates = [(root / p).resolve() for root in roots]
    else:
        raise SourceError("relative path given but no source roots configured")
    real = next((c for c in candidates if c.is_dir()), None)
    if real is None:
        raise SourceError("not a directory (or not accessible)")
    if not os.access(real, os.R_OK):
        raise SourceError("directory is not readable")
    return real
```
(Drop the old "path is outside the allowlisted source roots" rejection. Keep storing the resolved realpath in `add_source`.)

- [ ] **Step 4: Confine serving to registered sources** in `api/routers/stream.py` — build the allowlist from the DB, not the env:
```python
from pathlib import Path
from sqlalchemy import select
from framewise.db.models import Source
# inside stream(video_id):
    with make_session_factory(get_engine())() as s:
        roots = [Path(src.root_path) for src in s.scalars(select(Source))]
        try:
            path = resolve_video_path(s, video_id, roots)
        except (StreamError, OverflowError, ValueError):
            return JSONResponse(error("not_found", "video not available"), status_code=404)
    return FileResponse(str(path))
```
Leave `player/stream.py:resolve_video_path(session, video_id, roots)` and `contracts/pathsafety.py` UNCHANGED (still the symlink + containment guard). Remove the now-unused `get_settings().source_roots` line in the stream router if nothing else uses it there.

- [ ] **Step 5: Run new tests + regressions** — `pytest tests/test_sources_external.py tests/test_sources_api.py tests/test_player_stream.py tests/test_pathsafety.py -v` → PASS. (Existing `test_sources_api` adds a source under roots — still works via the relative/under-roots path; if any assertion depended on the outside-roots rejection, update it to reflect the new behavior and note it.)

- [ ] **Step 6: Lint + commit**
```bash
cd backend && uvx ruff check --select F framewise/sources/service.py framewise/api/routers/stream.py
git add backend/framewise/sources/service.py backend/framewise/api/routers/stream.py backend/tests/test_sources_external.py
git commit -m "feat(sources): accept any accessible absolute path; confine serving to registered sources"
```

---

## Task 2 (BE): Scan safety — an offline/empty source never tombstones the library

**Files:** Modify `backend/framewise/media/handlers.py`; Tests `backend/tests/test_scan_source_safety.py`.

**Interfaces — Produces:** `scan_source` sets `Source.status="unavailable"` and **returns without tombstoning** when the source path is missing/unreadable, or when it yields zero files while the source still has non-deleted videos. On a healthy scan it sets `status="idle"`.

- [ ] **Step 1: Read `media/handlers.py:scan_source` + `sources/rescan.py:tombstone_missing`** to match the session/idiom, then write failing tests `backend/tests/test_scan_source_safety.py` (build a Source + Videos in retired embedded database; invoke the handler with a `ctx={"conn": conn}` like existing scan tests):
```python
# (a) source.root_path does not exist → after scan_source: src.status=="unavailable",
#     existing videos are NOT marked deleted (tombstone skipped).
# (b) source.root_path exists but is EMPTY while the source has >=1 non-deleted video →
#     src.status=="unavailable", videos NOT tombstoned.
# (c) healthy: root has a video file on disk (touch a .mp4) + a stale DB video whose file is gone →
#     scan discovers the real file, the genuinely-missing one IS tombstoned, src.status=="idle".
```
> Reuse the scan-handler test setup from the existing scan tests (find them: grep `scan_source` under `backend/tests`). Use a real temp dir with a touched `.mp4` for the healthy case.

- [ ] **Step 2: Run → fail.**

- [ ] **Step 3: Add the availability + mass-tombstone guards** in `scan_source`, before/around discovery:
```python
import os
from sqlalchemy import func
from framewise.db.models import Video
# after loading src (and the existing advisory lock):
    root = Path(src.root_path)
    if not root.is_dir() or not os.access(root, os.R_OK):
        src.status = "unavailable"
        s.commit()
        log_event(ctx["conn"], "scan_source",
                  f"source path unavailable: {root}", job_id=ctx.get("job_id"))
        return
    files = list(discover_videos(root))
    existing = s.scalar(
        select(func.count(Video.id)).where(
            Video.source_id == src.id, Video.deleted == False)) or 0  # noqa: E712
    if not files and existing:
        # An empty result from a previously-populated source is almost always an
        # offline/stale mount, not a real mass-deletion. Do NOT tombstone.
        src.status = "unavailable"
        s.commit()
        log_event(ctx["conn"], "scan_source",
                  "source yielded 0 files but has existing videos — skipping tombstone "
                  "(likely offline mount)", job_id=ctx.get("job_id"))
        return
    seen: set[str] = set()
    n = 0
    for path in files:
        ...  # existing upsert + enqueue loop, unchanged
    tombstone_missing(s, src.id, seen)
    src.status = "idle"
    src.last_scanned_at = datetime.now(timezone.utc)
    s.commit()
```
Keep the existing advisory-lock + `src is None` handling. Ensure `os`, `func`, `Video` are imported.

- [ ] **Step 4: Run tests + the existing scan tests** — `pytest tests/test_scan_source_safety.py <existing scan test file> -v` → PASS.

- [ ] **Step 5: Lint + commit**
```bash
cd backend && uvx ruff check --select F framewise/media/handlers.py
git add backend/framewise/media/handlers.py backend/tests/test_scan_source_safety.py
git commit -m "fix(sources): never tombstone videos when a source mount is offline/empty (data-loss guard)"
```

---

## Task 3 (FE): Add-source UI accepts an absolute path + surfaces availability

**Files:** Modify `frontend/src/app/Settings.tsx` (+ `frontend/src/lib/api/models.ts` only if a `SourceItem.status` type needs widening); Tests `frontend/src/app/__tests__/Settings.sources.test.tsx` (create if absent — otherwise extend the existing Settings test).

**Interfaces — Consumes:** existing `useAddSource` (`{sub_path,label}`), `useSources`, source list with `status`. **Produces:** the path field accepts an absolute path; an "unavailable" source shows a clear hint.

- [ ] **Step 1: Write/extend failing test** — render the Settings sources panel (mock `useSources` to return one source with `status:"unavailable"` and one `"idle"`; mock `useAddSource`). Assert: (a) submitting an absolute path (e.g. `/media/movies`) calls `add.mutate({ sub_path: "/media/movies", label })`; (b) the `"unavailable"` source renders a visible hint (e.g. text matching /unavailable|not reachable/i). Use the repo's existing Settings test as the template (find it under `frontend/src/app/__tests__/`).

- [ ] **Step 2: Run → fail.**

- [ ] **Step 3: Update the form copy + status rendering** in `Settings.tsx`:
  - Relabel the path field from "Folder (under the configured media roots)" to **"Folder path"** with helper text: *"An absolute path the app can read — e.g. `/media/movies`, or a mounted SMB/NAS share. In Docker, bind-mount it into the api + worker containers first."* Placeholder `"/media/movies"`.
  - In the source list row, when `s.status === "unavailable"`, render the status in a warning style (e.g. `text-amber-600 dark:text-amber-400`) with a hint like *"path not reachable — check the mount"* (and keep showing `root_path`). Other statuses render as today.
  - No payload change (`{sub_path,label}` still); the backend now accepts absolute paths.

- [ ] **Step 4: Run test + typecheck + lint** — `cd frontend && pnpm vitest run src/app/__tests__/Settings*.test.tsx && pnpm tsc --noEmit && pnpm biome check src/app/Settings.tsx`.

- [ ] **Step 5: Commit**
```bash
git add frontend/src/app/Settings.tsx frontend/src/app/__tests__/Settings.sources.test.tsx frontend/src/lib/api/models.ts
git commit -m "feat(web): add-source accepts an absolute path; flag unavailable sources"
```

---

## Task 4 (Docker + docs): compose examples for local + SMB; document the model

**Files:** Modify `docker/docker-compose.yml`, `docker/.env.example`; create/append `docs/sources.md` (and link from the main README if one exists).

- [ ] **Step 1: Add commented mount examples to `docker/docker-compose.yml`** — under BOTH the `api` and `worker` services' `volumes:` (they must match), plus a top-level `volumes:` CIFS example. Keep them commented so the default still boots:
```yaml
# --- Extra video sources (Immich-style external libraries) ---
# Mount each location into BOTH api and worker, then add the in-container path
# in Settings → Sources. Local folder (read-only):
#   - "/host/path/to/Movies:/media/movies:ro"
# SMB/NAS share via a Docker CIFS volume (declared in the top-level volumes:):
#   - "nas-media:/media/nas:ro"
```
Top-level:
```yaml
volumes:
  framewise-data:
  # nas-media:
  #   driver: local
  #   driver_opts:
  #     type: cifs
  #     o: "username=${SMB_USER},password=${SMB_PASS},uid=10001,gid=10001,ro,vers=3.0"
  #     device: "//nas.local/media"
```
(`uid=10001,gid=10001` match the container's non-root `appuser`.)

- [ ] **Step 2: Add commented SMB vars to `docker/.env.example`:**
```
# SMB/NAS share for a CIFS volume (see docker-compose.yml volumes:)
# SMB_USER=youruser
# SMB_PASS=yourpassword
```

- [ ] **Step 3: Write `docs/sources.md`** — concise: the external-library model (app doesn't mount SMB; Docker/host does); local bind-mount example; SMB CIFS-volume example; "mount into api **and** worker"; add the in-container path in Settings; the GPU/ML box only needs frame images (not the mount); **unavailable-source safety** (an offline mount marks the source unavailable and won't delete your videos — remount + Rescan); no auto-watch on network drives → use Rescan.

- [ ] **Step 4: Validate compose still parses** — `docker compose -f docker/docker-compose.yml config >/dev/null && echo OK` (commented lines must not break parsing).

- [ ] **Step 5: Commit**
```bash
git add docker/docker-compose.yml docker/.env.example docs/sources.md
git commit -m "docs(sources): compose examples for local + SMB external sources; external-library guide"
```

---

## Self-Review
- **Local anywhere:** Task 1 (drop roots-containment for absolute paths) + Task 4 (bind-mount docs). ✓
- **SMB:** Task 4 (CIFS volume) + Task 1 (register the mounted path). No app-side mounting/creds — Immich-exact. ✓
- **Security:** serving allowlist = registered sources; `resolve_under_roots` symlink+containment guard untouched (Task 1). ✓
- **Data-loss safety:** offline/empty source → `unavailable`, no tombstone (Task 2). ✓
- **No migration:** `status="unavailable"` is a free string. ✓
- **Deferred (not over-engineering):** exclusion globs, scheduled scans, in-app SMB mounting.
