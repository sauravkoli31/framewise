# Dedicated Worker Lanes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run frame sampling and face detection concurrently through one general worker lane and one detection-only worker lane.

**Architecture:** Add a validated worker role and translate it into static queue include/exclude filters. Extend the existing atomic PostgreSQL claim operation to honor both filters, then run two one-process Compose services against the same queue: `worker` for all non-detection jobs and `detect-worker` for only `DETECT_FACES`.

**Tech Stack:** Python 3.12, Pydantic Settings, SQLAlchemy/PostgreSQL, pytest, Docker Compose, PowerShell deployment

**Spec:** `docs/superpowers/specs/2026-08-31-dedicated-worker-lanes-design.md`

## Global Constraints

- Preserve `FRAMEWISE_WORKER_ROLE=all` as the default for backward compatibility.
- The only valid roles are `all`, `general`, and `detect`.
- Keep `FRAMEWISE_WORKER_CONCURRENCY=1` for both production lanes.
- The general lane must never claim `DETECT_FACES`.
- The detect lane must never claim a non-`DETECT_FACES` job.
- Keep PostgreSQL `FOR UPDATE SKIP LOCKED`, lease epochs, retries, and worker IDs unchanged.
- Keep one ML-service process and one detect-worker process.
- Add no database migration and make no frontend change.

---

### Task 1: Worker role configuration and pure policy

**Files:**
- Create: `backend/framewise/worker/roles.py`
- Modify: `backend/framewise/config.py`
- Create: `backend/tests/test_worker_roles.py`
- Modify: `backend/tests/test_config.py`

**Interfaces:**
- Produces: `filters_for_role(role: str) -> tuple[set[JobType] | None, set[JobType]]` where the tuple is `(include_types, exclude_types)`.
- Produces: `Settings.worker_role: Literal["all", "general", "detect"]` with default `"all"`.

- [ ] **Step 1: Add failing role-policy tests**

```python
from framewise.contracts.enums import JobType
from framewise.worker.roles import filters_for_role


def test_all_role_is_unrestricted():
    assert filters_for_role("all") == (None, set())


def test_general_role_excludes_detection():
    assert filters_for_role("general") == (None, {JobType.DETECT_FACES})


def test_detect_role_includes_only_detection():
    assert filters_for_role("detect") == ({JobType.DETECT_FACES}, set())
```

- [ ] **Step 2: Extend config tests before implementation**

Add `FRAMEWISE_WORKER_ROLE` to `_SCATTERED_KNOB_ENVS`, assert the default is
`"all"`, assert environment value `"general"` is read, and add:

```python
import pytest
from pydantic import ValidationError


def test_worker_role_rejects_unknown_value(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_WORKER_ROLE", "anything")
    with pytest.raises(ValidationError):
        Settings()
```

- [ ] **Step 3: Run the focused tests and verify RED**

Run:

```bash
cd backend
PYTHONPATH=. FRAMEWISE_TEST_DATABASE_URL="$FRAMEWISE_TEST_DATABASE_URL" \
  .venv/bin/pytest tests/test_worker_roles.py tests/test_config.py -q
```

Expected: collection fails because `framewise.worker.roles` does not exist and
`Settings` has no `worker_role` field.

- [ ] **Step 4: Implement the minimal role policy**

Create `backend/framewise/worker/roles.py`:

```python
from framewise.contracts.enums import JobType


def filters_for_role(role: str) -> tuple[set[JobType] | None, set[JobType]]:
    if role == "general":
        return None, {JobType.DETECT_FACES}
    if role == "detect":
        return {JobType.DETECT_FACES}, set()
    return None, set()
```

In `config.py`, import `Literal` and add:

```python
worker_role: Literal["all", "general", "detect"] = "all"
```

- [ ] **Step 5: Run focused tests and verify GREEN**

Run the Step 3 command. Expected: all role/config tests pass.

- [ ] **Step 6: Commit Task 1**

```bash
git add backend/framewise/worker/roles.py backend/framewise/config.py \
  backend/tests/test_worker_roles.py backend/tests/test_config.py
git commit -m "feat(worker): define dedicated lane roles"
```

---

### Task 2: Atomic queue include filtering

**Files:**
- Modify: `backend/framewise/jobs/queue.py`
- Modify: `backend/tests/test_queue.py`

**Interfaces:**
- Consumes: `JobType` sets from Task 1.
- Produces: `claim_next(..., exclude_types: set | None = None, include_types: set | None = None)`.
- Preserves: existing positional parameters and all callers that only pass `exclude_types`.

- [ ] **Step 1: Add failing queue-filter tests**

```python
def test_claim_include_types_only_claims_matching_jobs(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.DETECT_FACES, {"video_id": 1}, priority=30)
        q.enqueue(s, JobType.SAMPLE_FRAMES, {"video_id": 1}, priority=40)
        s.commit()
    with eng.connect() as conn:
        job = q.claim_next(conn, "detect", 60,
                           include_types={JobType.DETECT_FACES})
        assert job is not None and job["type"] == JobType.DETECT_FACES.value
        assert q.claim_next(conn, "detect", 60,
                            include_types={JobType.DETECT_FACES}) is None


def test_claim_combined_include_and_exclude_returns_none(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.DETECT_FACES, {"video_id": 1}, priority=30)
        s.commit()
    with eng.connect() as conn:
        assert q.claim_next(
            conn, "paused-detect", 60,
            exclude_types={JobType.DETECT_FACES},
            include_types={JobType.DETECT_FACES},
        ) is None
```

- [ ] **Step 2: Run the new tests and verify RED**

Run:

```bash
cd backend
PYTHONPATH=. FRAMEWISE_TEST_DATABASE_URL="$FRAMEWISE_TEST_DATABASE_URL" \
  .venv/bin/pytest \
  tests/test_queue.py::test_claim_include_types_only_claims_matching_jobs \
  tests/test_queue.py::test_claim_combined_include_and_exclude_returns_none -q
```

Expected: `TypeError` because `claim_next` does not accept `include_types`.

- [ ] **Step 3: Implement include filtering in the atomic claim**

Append `include_types` to the signature. Build `include_sql` with distinct
parameter names (`:in0`, `:in1`, ...), return `None` immediately for an explicit
empty set, and place both filters inside the existing subquery:

```python
include_sql = ""
if include_types is not None:
    names = [t.value for t in include_types]
    if not names:
        return None
    placeholders = ",".join(f":in{i}" for i in range(len(names)))
    include_sql = f" AND type IN ({placeholders})"
    params.update({f"in{i}": name for i, name in enumerate(names)})
```

Use:

```sql
WHERE status='queued' AND attempts < max_attempts
  {include_sql}{exclude_sql}
ORDER BY priority, id
LIMIT 1 FOR UPDATE SKIP LOCKED
```

- [ ] **Step 4: Run all queue tests and verify GREEN**

```bash
cd backend
PYTHONPATH=. FRAMEWISE_TEST_DATABASE_URL="$FRAMEWISE_TEST_DATABASE_URL" \
  .venv/bin/pytest tests/test_queue.py -q
```

Expected: all queue tests pass, including the existing eight-thread no-double-claim test.

- [ ] **Step 5: Commit Task 2**

```bash
git add backend/framewise/jobs/queue.py backend/tests/test_queue.py
git commit -m "feat(jobs): filter atomic claims by worker lane"
```

---

### Task 3: Apply role filters in the worker loop

**Files:**
- Modify: `backend/framewise/worker/launcher.py`
- Modify: `backend/framewise/worker/loop.py`
- Modify: `backend/tests/test_worker_remote_unavailable.py`
- Create: `backend/tests/test_worker_lanes.py`

**Interfaces:**
- Consumes: `filters_for_role(Settings.worker_role)` and queue `include_types`.
- Produces: `run_forever(..., include_types=None, exclude_types=None)` and
  `worker_tick(..., include_types=None, exclude_types=None)`.
- Combines: static exclusions with `health.exclude_for(...)` using set union.

- [ ] **Step 1: Add failing lane-claim integration tests**

Seed one `SAMPLE_FRAMES` and one `DETECT_FACES` job. Claim through the real
PostgreSQL queue from two separate connections:

```python
from framewise.contracts.enums import JobType
from framewise.db.models import Base
from framewise.db.session import make_engine, make_session_factory
from framewise.faces.backends import MlConfig
from framewise.jobs import queue as q
from framewise.worker import loop
from framewise.worker.health import RemoteHealth
from framewise.worker.roles import filters_for_role


def _setup(tmp_db_url):
    eng = make_engine(tmp_db_url)
    Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def test_general_and_detect_lanes_claim_disjoint_work(tmp_db_url):
    eng, Session = _setup(tmp_db_url)
    with Session() as s:
        q.enqueue(s, JobType.DETECT_FACES, {"video_id": 1}, priority=30)
        q.enqueue(s, JobType.SAMPLE_FRAMES, {"video_id": 1}, priority=40)
        s.commit()

    general_include, general_exclude = filters_for_role("general")
    detect_include, detect_exclude = filters_for_role("detect")
    with eng.connect() as general, eng.connect() as detect:
        general_job = q.claim_next(
            general, "general", 60,
            exclude_types=general_exclude,
            include_types=general_include,
        )
        detect_job = q.claim_next(
            detect, "detect", 60,
            exclude_types=detect_exclude,
            include_types=detect_include,
        )
    assert general_job["type"] == JobType.SAMPLE_FRAMES.value
    assert detect_job["type"] == JobType.DETECT_FACES.value
```

Add focused worker-tick tests that capture the real arguments passed across the
loop-to-queue boundary:

```python
REMOTE = MlConfig("remote", "http://gpu:8001", "tok", 60.0, 16)


def _capture_tick(monkeypatch, eng, health, *, include_types, exclude_types):
    captured = {}
    monkeypatch.setattr(
        "framewise.faces.backends.resolve_ml_config", lambda session: REMOTE)
    monkeypatch.setattr(
        "framewise.worker.health.refresh_if_due",
        lambda cfg, state, now: state,
    )

    def fake_run_once(conn, worker_id, **kwargs):
        captured.update(kwargs)
        return False

    monkeypatch.setattr(loop, "run_once", fake_run_once)
    assert loop.worker_tick(
        eng, "lane", health,
        include_types=include_types,
        exclude_types=exclude_types,
    ) is False
    return captured


def test_unhealthy_detect_lane_has_include_and_dynamic_exclude(tmp_db_url, monkeypatch):
    eng, _ = _setup(tmp_db_url)
    captured = _capture_tick(
        monkeypatch, eng, RemoteHealth(healthy=False),
        include_types={JobType.DETECT_FACES}, exclude_types=set(),
    )
    assert captured["include_types"] == {JobType.DETECT_FACES}
    assert captured["exclude_types"] == {JobType.DETECT_FACES}


def test_general_lane_keeps_static_detection_exclusion(tmp_db_url, monkeypatch):
    eng, _ = _setup(tmp_db_url)
    captured = _capture_tick(
        monkeypatch, eng, RemoteHealth(healthy=True),
        include_types=None, exclude_types={JobType.DETECT_FACES},
    )
    assert captured["include_types"] is None
    assert captured["exclude_types"] == {JobType.DETECT_FACES}
```

- [ ] **Step 2: Run lane tests and verify RED**

```bash
cd backend
PYTHONPATH=. FRAMEWISE_TEST_DATABASE_URL="$FRAMEWISE_TEST_DATABASE_URL" \
  .venv/bin/pytest tests/test_worker_lanes.py \
  tests/test_worker_remote_unavailable.py -q
```

Expected: worker loop functions reject the new include/static-exclude arguments.

- [ ] **Step 3: Thread static filters through launcher and loop**

In `launcher.run_one()`:

```python
include_types, exclude_types = filters_for_role(s.worker_role)
run_forever(
    make_engine(s.database_url),
    worker_id=worker_id(),
    include_types=include_types,
    exclude_types=exclude_types,
)
```

Extend `worker_tick` and `run_forever` with the two optional filters. Before
calling `run_once`, compute:

```python
dynamic_exclude = exclude_for(cfg, health)
effective_exclude = set(exclude_types or set()) | dynamic_exclude
```

Pass `include_types` and `effective_exclude` to `run_once`, and extend `run_once`
to pass both sets to `q.claim_next`.

- [ ] **Step 4: Run worker and queue tests and verify GREEN**

```bash
cd backend
PYTHONPATH=. FRAMEWISE_TEST_DATABASE_URL="$FRAMEWISE_TEST_DATABASE_URL" \
  .venv/bin/pytest tests/test_worker_lanes.py \
  tests/test_worker_remote_unavailable.py tests/test_worker_health.py \
  tests/test_worker_loop_periodic.py tests/test_queue.py -q
```

- [ ] **Step 5: Commit Task 3**

```bash
git add backend/framewise/worker/launcher.py backend/framewise/worker/loop.py \
  backend/tests/test_worker_lanes.py backend/tests/test_worker_remote_unavailable.py
git commit -m "feat(worker): route jobs through dedicated lanes"
```

---

### Task 4: Docker Compose lane topology

**Files:**
- Modify: `docker/docker-compose.yml`
- Modify: `docker/.env.example`
- Modify: `scripts/docker_smoke.sh`

**Interfaces:**
- Consumes: `FRAMEWISE_WORKER_ROLE` and `FRAMEWISE_WORKER_CONCURRENCY`.
- Produces: Compose services `worker` (`general`) and `detect-worker` (`detect`).

- [ ] **Step 1: Add a failing Compose assertion before changing Compose**

After the existing Compose config validation in `scripts/docker_smoke.sh`, add:

```bash
COMPOSE_JSON=$(docker compose -f "$REPO_ROOT/docker/docker-compose.yml" \
  config --format json)
python3 -c '
import json, sys
d = json.load(sys.stdin)["services"]
assert d["worker"]["environment"]["FRAMEWISE_WORKER_ROLE"] == "general"
assert d["worker"]["environment"]["FRAMEWISE_WORKER_CONCURRENCY"] == "1"
assert d["detect-worker"]["environment"]["FRAMEWISE_WORKER_ROLE"] == "detect"
assert d["detect-worker"]["environment"]["FRAMEWISE_WORKER_CONCURRENCY"] == "1"
' <<<"$COMPOSE_JSON"
```

- [ ] **Step 2: Run only the Compose assertion and verify RED**

```bash
docker compose -f docker/docker-compose.yml config --format json | \
python3 -c 'import json,sys; d=json.load(sys.stdin)["services"]; assert d["detect-worker"]'
```

Expected: assertion/key failure because `detect-worker` is absent.

- [ ] **Step 3: Configure the general worker explicitly**

Add to the existing worker environment:

```yaml
FRAMEWISE_WORKER_ROLE: general
FRAMEWISE_WORKER_CONCURRENCY: "1"
```

- [ ] **Step 4: Add the detection worker service**

Duplicate the worker image, command, app environment, media/data mounts, DB
dependency, read-only filesystem, `/tmp`, capability drops, and DB health check.
Set:

```yaml
detect-worker:
  environment:
    FRAMEWISE_WORKER_ROLE: detect
    FRAMEWISE_WORKER_CONCURRENCY: "1"
```

Keep `mem_limit: 2g` and `cpus: 1.0` for the detection worker. Do not publish a port.

- [ ] **Step 5: Document role overrides in `.env.example`**

Explain that Compose fixes the two production roles and that
`FRAMEWISE_WORKER_ROLE=all` remains the non-Compose compatibility default.

- [ ] **Step 6: Run Compose validation and Docker smoke**

```bash
docker compose -f docker/docker-compose.yml config --quiet
./scripts/docker_smoke.sh
```

Expected: lane assertions and all existing image/API smoke checks pass.

- [ ] **Step 7: Commit Task 4**

```bash
git add docker/docker-compose.yml docker/.env.example scripts/docker_smoke.sh
git commit -m "feat(docker): run general and detection worker lanes"
```

---

### Task 5: Full verification, mainline integration, and Windows deployment

**Files:**
- No repository files created or modified beyond Tasks 1–4.
- Windows runtime: `F:\Framewise\docker-deploy\compose.yml`
- Windows rollback: `F:\Framewise\docker-deploy\compose.yml.pre-worker-lanes`

**Interfaces:**
- Consumes: tested app image and two Compose worker services.
- Produces: live overlapping sampling/detection intervals with lane ownership guarantees.

- [ ] **Step 1: Run the full backend suite against isolated pgvector PostgreSQL**

```bash
cd backend
PYTHONPATH=. FRAMEWISE_TEST_DATABASE_URL="$FRAMEWISE_TEST_DATABASE_URL" \
  .venv/bin/pytest -q
```

Expected: 100% pass with zero failures.

- [ ] **Step 2: Run repository deployment gates**

```bash
cd ..
git diff --check origin/master...HEAD
docker compose -f docker/docker-compose.yml config --quiet
./scripts/docker_smoke.sh
```

- [ ] **Step 3: Integrate the reviewed commits to the primary branch**

Rebase the isolated branch onto the current remote primary branch, fast-forward
the main checkout, and push:

```bash
git fetch origin
git rebase origin/master
git -C /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml pull --ff-only origin master
git -C /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml \
  merge --ff-only codex/dedicated-worker-lanes
git -C /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml push origin master
LANES_SHA=$(git rev-parse --short HEAD)
```

Do not stage the unrelated `analysis-report.md` or `issues-draft.md` files in the
main checkout.

- [ ] **Step 4: Build an immutable Windows app image**

Package tracked files from `LANES_SHA`. Because Docker Desktop public pulls fail
under the SSH logon session, layer the updated package over
`framewise-app:65f8b70-runtimefix1`, copying `backend/framewise/` to both:

```text
/app/backend/framewise/
/usr/local/lib/python3.12/site-packages/framewise/
```

Tag the result `framewise-app:${LANES_SHA}-lanes1`. Verify effective runtime file
hashes against the archive before changing services.

- [ ] **Step 5: Update Windows Compose with rollback protection**

Back up Compose to `compose.yml.pre-worker-lanes`. Point API, `worker`, and the new
`detect-worker` at the immutable lanes image. Set the two role/concurrency pairs
exactly as in Task 4. Validate with:

```powershell
docker compose --env-file .env -f compose.yml config --quiet
```

- [ ] **Step 6: Perform a lease-safe worker handoff**

Capture the old worker hostname, stop only the old worker, and transactionally
return jobs owned by `worker-<old-hostname>-%` to `queued` while clearing
`worker_id`, `lease_until`, and `started_at` and decrementing the interrupted
attempt. Start `worker` and `detect-worker`; recreate API only because the same
backend image serves it. Leave DB, ML service, Caddy, media, and data untouched.

- [ ] **Step 7: Verify live lane ownership and overlap**

Require all of the following before declaring completion:

```sql
-- General lane never owns detection.
SELECT count(*) FROM jobs
WHERE status='running' AND type='detect_faces'
  AND worker_id LIKE 'worker-<general-hostname>-%';

-- Detect lane never owns non-detection.
SELECT count(*) FROM jobs
WHERE status='running' AND type<>'detect_faces'
  AND worker_id LIKE 'worker-<detect-hostname>-%';

-- At least one completed interval overlaps across stages.
SELECT count(*)
FROM jobs s CROSS JOIN jobs d
WHERE s.type='sample_frames' AND d.type='detect_faces'
  AND s.finished_at IS NOT NULL AND d.finished_at IS NOT NULL
  AND s.started_at < d.finished_at AND d.started_at < s.finished_at
  AND s.finished_at > NOW() - INTERVAL '15 minutes'
  AND d.finished_at > NOW() - INTERVAL '15 minutes';
```

Expected results: `0`, `0`, and a positive overlap count. Also require API health
HTTP 200, both worker containers running, and no new API/worker errors.

- [ ] **Step 8: Roll back on any failed acceptance criterion**

Restore `compose.yml.pre-worker-lanes`, stop/remove `detect-worker`, requeue only
jobs owned by the stopped lane worker IDs, and recreate the original API/worker
from `framewise-app:65f8b70-runtimefix1`.
