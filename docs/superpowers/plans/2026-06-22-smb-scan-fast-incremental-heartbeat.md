# SMB Scan: Fast Walk + Incremental Commits + Lease Heartbeat

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix a source scan over SMB shares never completing because the recursive walk is slow, long scans exceed the 20-minute job lease and get reclaimed → restart forever.

**Architecture:** Three targeted changes — (1) replace `Path.rglob` with `os.scandir`-based DFS walk (no extra stat per entry, prunes junk dirs, skips unreadable subdirs without aborting); (2) add `renew_lease` to `queue.py` that heartbeats the job's `lease_until` via a self-committing fresh connection; (3) refactor `scan_source` to iterate lazily, commit progress incrementally every 60 s, and heartbeat the lease in the same loop — while preserving both existing data-loss guards (offline mount detection and mass-tombstone prevention).

**Tech Stack:** Python 3.12, SQLAlchemy 2.x (Core `Connection` + ORM `Session`), retired embedded database (default) + PostgreSQL, `os.scandir`, `time.monotonic`, `pytest`, `uvx ruff`

## Global Constraints

- Working directory: `/Users/sauravkoli/Documents/GitHub/temp-vid-player-ml`; backend under `backend/`
- Python venv: `backend/.venv`; activate with `. backend/.venv/bin/activate`; run pytest from `backend/` directory
- Branch: `feat/external-sources` — commit onto it; Conventional Commits; NO `Co-Authored-By` or AI footers
- Lint: `uvx ruff check --select F <file>` (no ruff binary in venv; always use `uvx`)
- Run all tests from `backend/`: `cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && . .venv/bin/activate && pytest ...`
- Data-loss guards MUST be preserved: Guard 1 (unavailable path) and Guard 2 (mass-tombstone prevention) must both remain intact
- Do NOT swallow exceptions mid-walk: an exception propagating from inside the lazy iteration must fail the job without triggering tombstone (safe by construction — tombstone only runs after the full loop)
- `os.environ.get("FRAMEWISE_JOB_LEASE_SECONDS", "1200")` is the env key for default lease duration

---

### Task 1: Fast `os.scandir`-based walk in `walk.py`

**Files:**
- Modify: `backend/framewise/sources/walk.py`
- Test: `backend/tests/test_sources_walk.py`

**Interfaces:**
- Produces: `discover_videos(root: Path) -> Iterator[Path]` — same signature as before, drop-in replacement
- Produces: `VIDEO_EXTENSIONS: set[str]` — unchanged
- Produces: `_SKIP_DIRS: set[str]` — new module-level constant

- [ ] **Step 1: Write the failing tests (new cases) in `test_sources_walk.py`**

Add these three new test cases after the existing two. The existing tests must continue to pass unchanged; these add new expectations for hidden-dir pruning and resilience to unreadable subdirs.

```python
import os
import stat
import sys
from framewise.sources.walk import discover_videos, VIDEO_EXTENSIONS


def test_skips_hidden_dirs(tmp_path):
    """Files inside hidden dirs (name starts with '.') must NOT be yielded."""
    (tmp_path / ".Trash").mkdir()
    (tmp_path / ".Trash" / "x.mp4").write_bytes(b"x")
    (tmp_path / "visible").mkdir()
    (tmp_path / "visible" / "a.mp4").write_bytes(b"x")
    found = sorted(p.name for p in discover_videos(tmp_path))
    assert found == ["a.mp4"], f"Expected only visible file, got {found}"


def test_skips_known_junk_dirs(tmp_path):
    """Files inside known junk/system dirs like @eaDir must NOT be yielded."""
    (tmp_path / "@eaDir").mkdir()
    (tmp_path / "@eaDir" / "y.mp4").write_bytes(b"x")
    (tmp_path / "$RECYCLE.BIN").mkdir()
    (tmp_path / "$RECYCLE.BIN" / "z.mkv").write_bytes(b"x")
    (tmp_path / "real.mp4").write_bytes(b"x")
    found = sorted(p.name for p in discover_videos(tmp_path))
    assert found == ["real.mp4"], f"Expected only real.mp4, got {found}"


def test_unreadable_subdir_does_not_abort(tmp_path):
    """An unreadable subdir must be silently skipped; other videos still found."""
    bad = tmp_path / "no_access"
    bad.mkdir()
    (bad / "hidden.mp4").write_bytes(b"x")
    (tmp_path / "good.mp4").write_bytes(b"x")
    # Make the dir unreadable. On systems where the process runs as root
    # (chmod 000 is irrelevant), we can't test the error path — skip that
    # sub-assert only (but still verify good.mp4 is found).
    os.chmod(bad, 0o000)
    try:
        found = sorted(p.name for p in discover_videos(tmp_path))
        # good.mp4 must always be found
        assert "good.mp4" in found, f"good.mp4 missing from {found}"
        # If we're NOT root, hidden.mp4 inside the locked dir must be absent
        if os.getuid() != 0:
            assert "hidden.mp4" not in found, (
                f"hidden.mp4 should not be readable from locked dir, got {found}"
            )
    finally:
        os.chmod(bad, 0o755)  # restore so tmp_path cleanup works
```

- [ ] **Step 2: Run the new tests to verify they FAIL**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && . .venv/bin/activate && pytest tests/test_sources_walk.py -v 2>&1 | tail -20
```

Expected: `test_skips_hidden_dirs` and `test_skips_known_junk_dirs` FAIL (rglob walks into hidden/junk dirs); `test_unreadable_subdir_does_not_abort` may ERROR or FAIL.

- [ ] **Step 3: Implement the new `walk.py`**

Replace the entire file content:

```python
import os
from collections.abc import Iterator
from pathlib import Path

VIDEO_EXTENSIONS = {
    ".mp4", ".m4v", ".mkv", ".mov", ".webm", ".avi", ".wmv",
    ".flv", ".mpg", ".mpeg", ".ts", ".3gp",
}
_SKIP_DIRS = {
    "@eaDir", "#recycle", "$RECYCLE.BIN", "lost+found",
    ".Trash", ".Trashes", ".Spotlight-V100", ".fseventsd",
}


def discover_videos(root: Path) -> Iterator[Path]:
    """Yield video files under root, recursively, via os.scandir (one readdir per
    dir; DirEntry caches type so no extra stat per entry — far faster over network
    shares than Path.rglob). Hidden + known junk/system dirs are pruned; directory
    symlinks are not followed; unreadable dirs/entries are skipped (not fatal)."""
    stack = [str(root)]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.startswith(".") or entry.name in _SKIP_DIRS:
                                continue
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            if os.path.splitext(entry.name)[1].lower() in VIDEO_EXTENSIONS:
                                yield Path(entry.path)
                    except OSError:
                        continue
        except OSError:
            continue
```

- [ ] **Step 4: Run all walk tests to verify they PASS**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && . .venv/bin/activate && pytest tests/test_sources_walk.py -v 2>&1 | tail -20
```

Expected: all 5 tests PASS.

- [ ] **Step 5: Lint**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && uvx ruff check --select F framewise/sources/walk.py
```

Expected: no output (no errors).

- [ ] **Step 6: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml && git add backend/framewise/sources/walk.py backend/tests/test_sources_walk.py && git commit -m "perf(sources): replace rglob with os.scandir walk; prune hidden/junk dirs"
```

---

### Task 2: `renew_lease` heartbeat in `queue.py`

**Files:**
- Modify: `backend/framewise/jobs/queue.py`
- Test: `backend/tests/test_queue.py`

**Interfaces:**
- Consumes: `_utcnow() -> datetime`, `timedelta`, `text(...)`, `Connection` — all already in `queue.py`
- Produces: `renew_lease(conn: Connection, job_id: int | None, lease_seconds: int | None = None) -> None`

- [ ] **Step 1: Write the failing test in `test_queue.py`**

Append this test at the end of `backend/tests/test_queue.py`:

```python
def test_renew_lease_extends_lease_until(tmp_db_url):
    """renew_lease must update lease_until into the future and the new value
    must be immediately visible on a second connection (self-commit)."""
    from datetime import datetime, timezone, timedelta
    from sqlalchemy import text as _text
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.NOOP, {})
        s.commit()
    with eng.connect() as conn:
        # Claim the job with a very short (already-elapsed) lease
        job = q.claim_next(conn, worker_id="w1", lease_seconds=-1)
        assert job is not None
        job_id = job["id"]

        # Record the original (past) lease_until
        orig = conn.execute(
            _text("SELECT lease_until FROM jobs WHERE id=:i"), {"i": job_id}
        ).scalar()
        assert orig is not None

        # Renew to a fresh 1200-second lease
        q.renew_lease(conn, job_id, lease_seconds=1200)

        # Verify via a SEPARATE connection that the new lease is already committed
    with eng.connect() as conn2:
        new_lease = conn2.execute(
            _text("SELECT lease_until FROM jobs WHERE id=:i"), {"i": job_id}
        ).scalar()
        assert new_lease is not None
        # The new lease_until must be strictly after now
        new_dt = datetime.fromisoformat(new_lease).replace(tzinfo=timezone.utc)
        assert new_dt > datetime.now(timezone.utc), (
            f"Expected lease_until in future, got {new_dt}"
        )
        # And it must be strictly later than the original expired lease
        orig_dt = datetime.fromisoformat(orig).replace(tzinfo=timezone.utc)
        assert new_dt > orig_dt, (
            f"Expected new_lease > orig_lease, but {new_dt} <= {orig_dt}"
        )


def test_renew_lease_noop_when_job_id_none(tmp_db_url):
    """renew_lease(conn, None) must be a no-op (no exception, no DB change)."""
    eng, Session = _setup(tmp_db_url)
    with eng.connect() as conn:
        q.renew_lease(conn, None)  # must not raise
```

- [ ] **Step 2: Run the new tests to verify they FAIL**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && . .venv/bin/activate && pytest tests/test_queue.py::test_renew_lease_extends_lease_until tests/test_queue.py::test_renew_lease_noop_when_job_id_none -v 2>&1 | tail -15
```

Expected: AttributeError or ImportError on `q.renew_lease`.

- [ ] **Step 3: Add `import os` and `renew_lease` to `queue.py`**

At the top of `backend/framewise/jobs/queue.py`, `import os` is not present. Add it alongside the other stdlib imports. Then append the function at the bottom of the file.

First, add `import os` — insert it as the first line (the file currently starts with `import json`):

In `backend/framewise/jobs/queue.py`, change:
```python
import json
from datetime import datetime, timedelta, timezone
```
to:
```python
import json
import os
from datetime import datetime, timedelta, timezone
```

Then append at the very end of the file (after the `reclaim_orphans` function):

```python


def renew_lease(conn: Connection, job_id: int | None, lease_seconds: int | None = None) -> None:
    """Extend a running job's lease (heartbeat) so a long handler isn't reclaimed
    as an orphan. Self-commits on a fresh connection from the same engine so the
    new lease_until is visible to reclaim_orphans immediately. No-op if job_id is None."""
    if job_id is None:
        return
    if lease_seconds is None:
        lease_seconds = int(os.environ.get("FRAMEWISE_JOB_LEASE_SECONDS", "1200"))
    lease_until = (_utcnow() + timedelta(seconds=lease_seconds)).isoformat()
    with conn.engine.connect() as c:
        c.execute(text("UPDATE jobs SET lease_until=:l WHERE id=:i AND status='running'"),
                  {"l": lease_until, "i": job_id})
        c.commit()
```

- [ ] **Step 4: Run the new tests to verify they PASS**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && . .venv/bin/activate && pytest tests/test_queue.py -v 2>&1 | tail -20
```

Expected: all queue tests PASS.

- [ ] **Step 5: Lint**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && uvx ruff check --select F framewise/jobs/queue.py
```

Expected: no output.

- [ ] **Step 6: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml && git add backend/framewise/jobs/queue.py backend/tests/test_queue.py && git commit -m "feat(jobs): add renew_lease heartbeat to extend running job's lease_until"
```

---

### Task 3: Lazy + incremental + heartbeat `scan_source` in `handlers.py`

**Files:**
- Modify: `backend/framewise/media/handlers.py`
- Test: `backend/tests/test_scan_source_safety.py` (existing 3 cases must still pass)

**Interfaces:**
- Consumes: `discover_videos(root: Path) -> Iterator[Path]` from Task 1 (lazy generator)
- Consumes: `q.renew_lease(conn: Connection, job_id: int | None, lease_seconds: int | None = None) -> None` from Task 2
- Consumes: `func` from `sqlalchemy` (already imported), `Video` (already imported), `time` (new stdlib import)

- [ ] **Step 1: Verify the existing safety tests still pass before touching anything**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && . .venv/bin/activate && pytest tests/test_scan_source_safety.py -v 2>&1 | tail -15
```

Expected: 3 tests PASS (baseline).

- [ ] **Step 2: Implement the lazy + incremental `scan_source` in `handlers.py`**

Replace only the `scan_source` function body. The function signature and decorator stay the same. Add `import time` at the top of the file (alongside the existing `import os`).

**Add `import time`** — in `backend/framewise/media/handlers.py`, change:
```python
import os
from contextlib import contextmanager
```
to:
```python
import os
import time
from contextlib import contextmanager
```

**Replace the `scan_source` function** — find the current function body (lines 72–128 in the file you read) and replace it entirely with:

```python
@register(JobType.SCAN_SOURCE)
def scan_source(payload, ctx):
    with Session(bind=ctx["conn"]) as s:
        # Peer of purge_source's lock (see SOURCE_OP_LOCK_NS): a delete/rebuild for
        # this source can't run while we upsert its videos, and once a delete has
        # committed this scan sees no source and exits cleanly below.
        if s.bind.dialect.name == "postgresql":
            s.execute(text("SELECT pg_advisory_xact_lock(:ns, :sid)"),
                      {"ns": SOURCE_OP_LOCK_NS, "sid": payload["source_id"]})
        src = s.scalar(select(Source).where(Source.id == payload["source_id"]))
        if src is None:
            raise RuntimeError("source not found")

        # Guard 1 — Availability: if the source root is not a readable directory,
        # the mount is offline or the path was never set up correctly.  Do NOT
        # run discovery or tombstone anything; just mark unavailable and bail out.
        root = Path(src.root_path)
        if not root.is_dir() or not os.access(root, os.R_OK):
            src.status = "unavailable"
            s.commit()
            log_event(ctx["conn"], "scan_source",
                      f"source path unavailable: {root}", job_id=ctx.get("job_id"))
            return

        # Guard 2 — Mass-tombstone: count existing non-deleted videos BEFORE the
        # walk so we can detect an offline/stale mount that yields 0 files while
        # the library is already populated.
        existing = s.scalar(select(func.count(Video.id)).where(
            Video.source_id == src.id, Video.deleted == False)) or 0  # noqa: E712

        seen: set[str] = set()
        n = 0
        found_any = False
        last_beat = time.monotonic()
        for path in discover_videos(root):
            found_any = True
            v, created = upsert_video(s, src.id, path)
            seen.add(v.content_hash)
            n += 1
            # Only (re)process new videos or ones that never finished. A moved
            # video (created=False) keeps its valid metadata/thumbnail/frames —
            # only its path was updated — so it must NOT be reprocessed, and an
            # already-ready video must not regress through the pipeline.
            if created or v.status == VideoStatus.PENDING.value:
                q.enqueue(s, JobType.PROBE, {"video_id": v.id}, priority=10)
            if time.monotonic() - last_beat > 60:
                s.commit()  # persist progress incrementally (survives a reclaim)
                q.renew_lease(ctx["conn"], ctx.get("job_id"))  # heartbeat the lease
                last_beat = time.monotonic()

        if not found_any and existing:
            # Guard 2 — populated source yielded nothing → almost certainly an
            # offline/empty mount, not a real mass-deletion. Do NOT tombstone.
            src.status = "unavailable"
            s.commit()
            log_event(ctx["conn"], "scan_source",
                      "source yielded 0 files but has existing videos — skipping tombstone "
                      "(likely offline mount)", job_id=ctx.get("job_id"))
            return

        tombstone_missing(s, src.id, seen)
        src.status = "idle"
        src.last_scanned_at = datetime.now(timezone.utc)
        s.commit()
    log_event(ctx["conn"], "scan_source", f"discovered {n} video(s)", job_id=ctx.get("job_id"))
```

- [ ] **Step 3: Run the safety tests to verify they PASS**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && . .venv/bin/activate && pytest tests/test_scan_source_safety.py -v 2>&1 | tail -15
```

Expected: 3 tests PASS.

- [ ] **Step 4: Run the full media handler and rescan test suite**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && . .venv/bin/activate && pytest tests/test_media_handlers.py tests/test_rescan.py -v 2>&1 | tail -20
```

Expected: all tests PASS.

- [ ] **Step 5: Lint**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && uvx ruff check --select F framewise/media/handlers.py
```

Expected: no output.

- [ ] **Step 6: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml && git add backend/framewise/media/handlers.py && git commit -m "perf(scan): lazy iteration + incremental commits + lease heartbeat in scan_source"
```

---

### Task 4: Full test sweep + report

**Files:**
- Write: `/Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/.git/sdd/es-fixA-report.md`

**Interfaces:**
- Consumes: all three modified files from Tasks 1–3

- [ ] **Step 1: Run the full targeted test suite**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && . .venv/bin/activate && pytest tests/test_sources_walk.py tests/test_scan_source_safety.py tests/test_media_handlers.py tests/test_rescan.py tests/test_queue.py -v 2>&1
```

Capture the full output. Expected: all tests PASS, 0 failures.

- [ ] **Step 2: Run lint across all three changed files**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && uvx ruff check --select F framewise/sources/walk.py framewise/jobs/queue.py framewise/media/handlers.py
```

Expected: no output (clean).

- [ ] **Step 3: Write the report to `.git/sdd/es-fixA-report.md`**

Create the directory if needed: `mkdir -p /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/.git/sdd`

Write the report with:
- What changed in each of the three files
- How the data-loss guard is preserved through the lazy refactor (Guard 1 check before the loop; Guard 2 `found_any` flag checked after the loop; tombstone only if loop ran and found files; exception during walk propagates → job fails → no tombstone)
- How the heartbeat commits (fresh `conn.engine.connect()` in `renew_lease` → self-commit visible to `reclaim_orphans` immediately; 60-second monotonic beat in the scan loop)
- Full pytest output
- Full lint output

- [ ] **Step 4: Final commit (report only)**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml && git add .git/sdd/es-fixA-report.md 2>/dev/null; echo "report written (not tracked by git — .git/ is not tracked)"
```

Note: `.git/sdd/` is inside `.git/` and is never tracked by git. No commit needed for the report file itself.
