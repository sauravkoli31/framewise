# PostgreSQL-Only pgvector Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make PostgreSQL 17 with pgvector the only Framewise database, store embeddings and bounding boxes in native PostgreSQL types, accelerate reference search, and remove the legacy file-database implementation completely.

**Architecture:** Psycopg 3 and SQLAlchemy use one mandatory PostgreSQL URL. pgvector `Vector(512)` columns hold normalized embeddings, PostgreSQL `REAL[]` columns hold bounding boxes, a single Alembic baseline creates the complete schema plus HNSW/trigram indexes, and pytest isolates each test in a unique schema inside `framewise_test`. Existing Python/NumPy clustering and exact similarity ranking remain authoritative.

**Tech Stack:** Python 3.12, SQLAlchemy 2, Alembic, Psycopg 3, PostgreSQL 17, pgvector, pg_trgm, NumPy, pytest, PowerShell.

**Spec:** `docs/superpowers/specs/2026-08-29-postgresql-pgvector-design.md`

## Global Constraints

- PostgreSQL 17 is the only database and `FRAMEWISE_DATABASE_URL` is mandatory.
- Production PostgreSQL listens only on `127.0.0.1:5432` and stores its cluster below `F:\Framewise\postgres\data`.
- Required extensions are exactly `vector` and `pg_trgm`.
- Embeddings are normalized finite `float32` vectors with exactly 512 components.
- `faces.bbox` is required and `person_references.bbox` is nullable; each present box is four finite values in `[x1, y1, x2, y2]` order with positive width and height.
- Existing Python clustering, medoid selection, automatic assignment, and reference-poisoning behavior do not change.
- Tests use `FRAMEWISE_TEST_DATABASE_URL`, whose database name contains `test`, and one unique schema per test.
- No legacy database runtime, dependency, test, migration, deployment, or documentation path remains.

---

### Task 1: Mandatory PostgreSQL configuration and engine

**Files:**
- Modify: `backend/framewise/config.py`
- Modify: `backend/framewise/db/session.py`
- Modify: `backend/pyproject.toml`
- Modify: `backend/.env.example`
- Test: `backend/tests/test_config_database_url.py`
- Test: `backend/tests/test_db_engine.py`

**Interfaces:**
- Produces: `Settings.database_url: str`, `make_engine(url: str, *, read_only: bool = False) -> Engine`, and the `pgvector>=0.3` dependency.
- Consumes: `postgresql+psycopg://` URLs only.

- [x] **Step 1: Write failing configuration and engine tests**

```python
def test_database_url_is_required(monkeypatch):
    monkeypatch.delenv("FRAMEWISE_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="FRAMEWISE_DATABASE_URL"):
        Settings(_env_file=None)

def test_database_url_rejects_other_dialects():
    with pytest.raises(ValidationError, match="postgresql\\+psycopg"):
        Settings(database_url="mysql://u:p@h/db", _env_file=None)

def test_make_engine_rejects_other_dialects():
    with pytest.raises(ValueError, match="PostgreSQL"):
        make_engine("mysql://u:p@h/db")
```

- [x] **Step 2: Run the tests and confirm they fail because defaults/alternate dialects are still accepted**

Run: `cd backend && uv run pytest tests/test_config_database_url.py tests/test_db_engine.py -q`

- [x] **Step 3: Implement mandatory validation and a PostgreSQL-only pooled engine**

```python
database_url: str = Field(validation_alias="FRAMEWISE_DATABASE_URL")

@field_validator("database_url")
@classmethod
def _postgresql_psycopg_only(cls, value: str) -> str:
    if make_url(value).drivername != "postgresql+psycopg":
        raise ValueError("FRAMEWISE_DATABASE_URL must use postgresql+psycopg://")
    return value
```

`make_engine` validates the same driver name and constructs `QueuePool(pool_size=5, max_overflow=5, pool_pre_ping=True, pool_recycle=1800)` with no connect listener or local-file settings. Add `pgvector>=0.3` beside Psycopg and update the environment example with production and test URLs.

- [x] **Step 4: Run the targeted tests and commit the slice**

Run: `cd backend && uv run pytest tests/test_config_database_url.py tests/test_db_engine.py -q`

Commit: `feat(db): require PostgreSQL configuration`

### Task 2: Schema-isolated PostgreSQL test harness

**Files:**
- Modify: `backend/tests/conftest.py`
- Modify: test helpers that construct local database URLs
- Delete: tests whose only purpose is legacy-dialect behavior
- Test: `backend/tests/test_db_safety_guard.py`
- Test: `backend/tests/test_session.py`

**Interfaces:**
- Produces: `test_schema_url: str`, compatibility fixture `tmp_db_url: str`, and per-test `search_path` isolation.
- Consumes: `FRAMEWISE_TEST_DATABASE_URL` naming a dedicated test database with schema create/drop permission.

- [x] **Step 1: Write failing safety/isolation tests**

```python
def test_test_database_is_mandatory(monkeypatch):
    monkeypatch.delenv("FRAMEWISE_TEST_DATABASE_URL", raising=False)
    assert _validated_test_database_url() raises UsageError

def test_two_schema_urls_do_not_share_rows(schema_url_factory):
    left = schema_url_factory()
    right = schema_url_factory()
    insert_source(left, "left")
    assert source_count(right) == 0
```

- [x] **Step 2: Run them and confirm failure against the current local-file fixtures**

Run: `cd backend && uv run pytest tests/test_db_safety_guard.py tests/test_session.py -q`

- [x] **Step 3: Implement the schema fixture**

Validate that the URL uses `postgresql+psycopg`, its database name contains `test`, and `vector`/`pg_trgm` exist. Generate `schema_name = f"fw_test_{uuid.uuid4().hex}"`, create it with a control connection, return a URL whose Psycopg options value is `f"-csearch_path={schema_name},public"`, set `FRAMEWISE_DATABASE_URL` to that URL for the test, clear cached engines, and drop the schema with `CASCADE` during teardown.

- [x] **Step 4: Convert all backend tests to the shared PostgreSQL fixture and remove dialect skips/branches**

Replace ad-hoc local file URLs with `tmp_db_url`/`test_schema_url`, keep real transactions and threads, and preserve each test's observable assertions. PostgreSQL concurrency tests become unconditional.

- [x] **Step 5: Run harness tests and commit**

Run: `cd backend && uv run pytest tests/test_db_safety_guard.py tests/test_session.py tests/test_queue_skiplocked_pg.py tests/test_recluster_lock_pg.py -q`

Commit: `test(db): isolate tests in PostgreSQL schemas`

### Task 3: Native embedding and bounding-box contracts

**Files:**
- Modify: `backend/framewise/contracts/embeddings.py`
- Create: `backend/framewise/contracts/bboxes.py`
- Modify: `backend/framewise/db/models.py`
- Modify: all backend call sites and tests using packed embeddings or JSON boxes
- Test: `backend/tests/test_embeddings.py`
- Test: `backend/tests/test_models.py`
- Test: `backend/tests/db/test_reference_search_model.py`

**Interfaces:**
- Produces: `embedding_vector(value) -> list[float]`, `embedding_array(value) -> np.ndarray`, `bbox_vector(value, *, nullable=False) -> list[float] | None`.
- Produces ORM columns `Face.embedding`, `FaceCluster.centroid`, `PersonReference.embedding` as `Vector(512)` and box columns as `ARRAY(REAL)`.

- [x] **Step 1: Write failing native-value validation and round-trip tests**

```python
def test_embedding_vector_normalizes_finite_512_values():
    value = np.arange(1, 513, dtype=np.float32)
    stored = embedding_vector(value)
    assert len(stored) == 512
    assert np.linalg.norm(np.asarray(stored, np.float32)) == pytest.approx(1.0)

@pytest.mark.parametrize("bad", [np.zeros(512), np.ones(511), [float("nan")] * 512])
def test_embedding_vector_rejects_invalid_values(bad):
    with pytest.raises(ValueError):
        embedding_vector(bad)

@pytest.mark.parametrize("bad", [[1, 2, 3], [1, 2, 1, 4], [0, 0, float("inf"), 4]])
def test_bbox_vector_rejects_invalid_values(bad):
    with pytest.raises(ValueError):
        bbox_vector(bad)
```

- [x] **Step 2: Run them and confirm failure because byte/JSON contracts remain**

Run: `cd backend && uv run pytest tests/test_embeddings.py tests/test_models.py tests/db/test_reference_search_model.py -q`

- [x] **Step 3: Implement native contracts and ORM validators**

Use `np.asarray(value, dtype=np.float32)`, exact shape checks, `np.isfinite`, and L2 normalization. Map vector columns with `pgvector.sqlalchemy.Vector(512)`, map boxes with `postgresql.ARRAY(REAL)`, add `@validates` hooks, and add check constraints for cardinality, finite bounds, and positive width/height.

- [x] **Step 4: Convert production consumers and fixtures**

Replace persistence calls with `embedding_vector`, retrieval calls with `embedding_array`, direct box JSON with native lists, and keep ML HTTP wire conversion as numeric lists rather than database-byte encoding. Update hero rendering, diagnostics, references, clustering, suggestions, medoids, API serializers, and their tests.

- [x] **Step 5: Run embedding/face behavior tests and commit**

Run: `cd backend && uv run pytest tests/test_embeddings.py tests/test_models.py tests/test_faces_cluster_online.py tests/test_faces_recluster.py tests/test_faces_medoids.py tests/test_faces_suggest.py tests/test_faces_hero.py tests/db/test_reference_search_model.py -q`

Commit: `feat(faces): store native vectors and bounding boxes`

### Task 4: Single PostgreSQL baseline and indexes

**Files:**
- Delete: `backend/framewise/alembic/versions/*.py` historical revisions
- Create: `backend/framewise/alembic/versions/20260829_pgvector_baseline.py`
- Modify: `backend/framewise/alembic/env.py`
- Modify: `backend/alembic.ini`
- Test: `backend/tests/test_alembic_upgrade.py`
- Test: `backend/tests/test_query_indexes.py`

**Interfaces:**
- Produces revision `20260829_pgvector_baseline` with the complete `Base.metadata` schema and extension/index DDL.
- Consumes no predecessor revision.

- [x] **Step 1: Write failing clean-upgrade and catalog tests**

```python
def test_baseline_creates_required_extensions_and_native_columns(migrated_schema):
    assert extension_names() >= {"vector", "pg_trgm"}
    assert column_type("faces", "embedding") == "vector(512)"
    assert column_type("faces", "bbox") == "real[]"

def test_baseline_creates_hnsw_and_trigram_indexes(migrated_schema):
    definitions = index_definitions()
    assert "USING hnsw" in definitions["ix_faces_embedding_hnsw"]
    assert "vector_cosine_ops" in definitions["ix_faces_embedding_hnsw"]
    assert "gin_trgm_ops" in definitions["ix_videos_filename_trgm"]
```

- [x] **Step 2: Run and confirm failure against the historical chain**

Run: `cd backend && uv run pytest tests/test_alembic_upgrade.py tests/test_query_indexes.py -q`

- [x] **Step 3: Replace the chain with one PostgreSQL baseline**

The baseline executes `CREATE EXTENSION IF NOT EXISTS vector` and `pg_trgm`, creates every current table and relational index, then creates:

```sql
CREATE INDEX ix_faces_embedding_hnsw ON faces
USING hnsw (embedding vector_cosine_ops)
WHERE embedding IS NOT NULL AND quality_flags = 0 AND ignored = false;
CREATE INDEX ix_videos_filename_trgm ON videos USING gin (lower(filename) gin_trgm_ops);
CREATE INDEX ix_people_name_trgm ON people USING gin (lower(name) gin_trgm_ops);
```

Alembic always reads the validated PostgreSQL URL and uses normal PostgreSQL DDL without batch mode or dialect branching.

- [x] **Step 4: Run migration/index tests and commit**

Run: `cd backend && uv run pytest tests/test_alembic_upgrade.py tests/test_query_indexes.py -q`

Commit: `feat(db): add PostgreSQL pgvector baseline`

### Task 5: PostgreSQL queue, source, search, and health behavior

**Files:**
- Modify: `backend/framewise/jobs/sql.py`
- Modify: `backend/framewise/jobs/queue.py`
- Modify: `backend/framewise/jobs/logs.py`
- Modify: `backend/framewise/jobs/progress.py`
- Modify: source/media/API modules containing dialect workarounds
- Modify: `backend/framewise/api/app.py`
- Modify: `backend/framewise/api/routers/system.py`
- Create: `backend/framewise/db/readiness.py`
- Test: relevant queue/source/API health suites

**Interfaces:**
- Produces: PostgreSQL-only JSON payload predicates, `FOR UPDATE SKIP LOCKED` claiming, lease renewal on an independent transaction, and `check_database_readiness(engine) -> None`.

- [x] **Step 1: Write failing readiness and PostgreSQL queue tests**

```python
def test_health_returns_unavailable_when_database_query_fails(client, monkeypatch):
    monkeypatch.setattr(readiness, "check_database_readiness", raising_probe)
    assert client.get("/api/health").status_code == 503

def test_two_workers_claim_disjoint_jobs(test_schema_url):
    assert concurrently_claimed_ids(test_schema_url) == set(enqueued_ids)
```

- [x] **Step 2: Run and confirm the health route is static and legacy branches remain**

Run: `cd backend && uv run pytest tests/test_smoke.py tests/test_queue_skiplocked_pg.py tests/test_job_lease_renewal.py -q`

- [x] **Step 3: Implement PostgreSQL-only runtime behavior**

Use PostgreSQL JSON text extraction (`payload ->> :key`), `FOR UPDATE SKIP LOCKED`, `RETURNING`, schema/extension/revision startup probes, and `SELECT 1` health readiness. Remove alternate-dialect SQL, numeric-range workarounds, variable-limit chunking whose only purpose was the removed database, and stale lock comments while retaining batching that bounds memory or transaction duration.

- [x] **Step 4: Run queue/source/API suites and commit**

Run: `cd backend && uv run pytest tests/test_queue.py tests/test_queue_coalesce.py tests/test_queue_exclude_release.py tests/test_queue_skiplocked_pg.py tests/test_job_lease_renewal.py tests/sources tests/test_sources_api.py tests/test_smoke.py -q`

Commit: `refactor(db): use PostgreSQL runtime semantics`

### Task 6: HNSW reference shortlist with exact NumPy reranking

**Files:**
- Modify: `backend/framewise/config.py`
- Modify: `backend/framewise/faces/reference_search_handler.py`
- Create: `backend/framewise/faces/vector_search.py`
- Modify: `backend/framewise/faces/reference_match.py`
- Test: `backend/tests/faces/test_reference_search_handler.py`
- Create: `backend/tests/faces/test_vector_search.py`

**Interfaces:**
- Produces: `shortlist_face_ids(session, reference_vectors, *, candidate_limit, cosine_floor) -> tuple[list[int], bool]` and setting `reference_candidate_limit: int`.
- Consumes: normalized query vectors and the partial HNSW index.

- [x] **Step 1: Write failing shortlist/rerank/truncation tests**

```python
def test_shortlist_uses_cosine_candidates_then_exactly_reranks(session):
    ids, truncated = shortlist_face_ids(session, [query], candidate_limit=3, cosine_floor=.4)
    assert ids == [hand_ranked_best, hand_ranked_second, hand_ranked_third]
    assert truncated is True

def test_reference_search_preserves_exact_video_score_order(session):
    run_reference_search(session, query)
    assert result_video_ids() == [expected_best_video, expected_second_video]
```

- [x] **Step 2: Run and confirm the new API is absent**

Run: `cd backend && uv run pytest tests/faces/test_vector_search.py tests/faces/test_reference_search_handler.py -q`

- [x] **Step 3: Implement the bounded HNSW shortlist**

For each reference vector, query eligible faces ordered by `Face.embedding.cosine_distance(vector)`, apply distance `<= 1 - cosine_floor`, fetch at most `candidate_limit + 1`, union IDs, mark truncation if the extra row exists or the union reaches the ceiling, load those embeddings, and recompute all cosine values with existing NumPy ranking before folding results by video.

- [x] **Step 4: Run reference and clustering parity suites and commit**

Run: `cd backend && uv run pytest tests/faces/test_vector_search.py tests/faces/test_reference_search.py tests/faces/test_reference_search_handler.py tests/faces/test_reference_poisoning_guard.py tests/test_two_stage_labels.py tests/test_faces_recluster_constraints.py -q`

Commit: `feat(search): shortlist faces with pgvector HNSW`

### Task 7: Deployment, documentation, and repository cleanup

**Files:**
- Modify: `deploy/windows/start-framewise.ps1`
- Modify: `deploy/windows/stop-framewise.ps1`
- Modify: `deploy/windows/README.md`
- Create: `deploy/windows/install-postgresql.ps1`
- Modify: `docker/docker-compose.yml`
- Modify: `docker/entrypoint.sh`
- Modify: `README.md`
- Modify: `docs/postgres.md`
- Modify/delete: every remaining file found by the legacy-database trace scan
- Test: `backend/tests/test_repository_database_policy.py`

**Interfaces:**
- Produces: an idempotent native Windows PostgreSQL/pgvector installation path rooted on `F:`, loopback-only database configuration, and clean startup ordering.

- [x] **Step 1: Write a failing repository policy test**

The test walks source, test, migration, manifest, deployment, and documentation files and fails on legacy driver imports, URL schemes, dependency names, file extensions, PRAGMA commands, or obsolete database-specific prose. Only Git metadata, virtual environments, dependency caches, and generated build output are excluded.

- [x] **Step 2: Run it and capture every remaining violation**

Run: `cd backend && uv run pytest tests/test_repository_database_policy.py -q`

- [x] **Step 3: Implement deployment scripts and clean active repository traces**

The installer places PostgreSQL 17 binaries under `F:\Framewise\postgres\17`, initializes `F:\Framewise\postgres\data`, installs pgvector for that server, configures `listen_addresses='127.0.0.1'`, creates production/test roles and databases, enables extensions, and writes no secret to version control. Startup waits on `pg_isready`, runs `alembic upgrade head`, then starts API/workers. Docker development uses a pgvector PostgreSQL 17 image and healthcheck.

- [x] **Step 4: Run the policy test plus static script checks and commit**

Run: `cd backend && uv run pytest tests/test_repository_database_policy.py -q`

Run: `git diff --check`

Commit: `chore(db): remove legacy database support`

### Task 8: Full verification and implementation handoff

**Files:**
- Modify: this plan's checkboxes as tasks complete

**Interfaces:**
- Consumes all prior tasks; produces a verified local-development build ready for later Windows deployment.

- [x] **Step 1: Run the complete backend suite against PostgreSQL**

Run: `cd backend && FRAMEWISE_TEST_DATABASE_URL="$FRAMEWISE_TEST_DATABASE_URL" uv run pytest -q`

- [x] **Step 2: Run backend package and migration checks**

Run: `cd backend && uv lock --check`

Run: `cd backend && uv run alembic -x url="$FRAMEWISE_TEST_DATABASE_URL" upgrade head`

- [x] **Step 3: Run the frontend suite and production build**

Run: `cd frontend && pnpm test --run`

Run: `cd frontend && pnpm build`

- [x] **Step 4: Verify source policy and worktree integrity**

Run: `cd backend && uv run pytest tests/test_repository_database_policy.py -q`

Run: `git diff --check`

Run: `git status --short`

- [x] **Step 5: Use the finishing-a-development-branch skill and present the verified handoff options**
