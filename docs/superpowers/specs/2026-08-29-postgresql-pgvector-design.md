# PostgreSQL-Only pgvector Architecture

**Date:** 2026-08-29

**Status:** Approved

## Objective

Make PostgreSQL 17 the only Framewise database, store all face embeddings as
native pgvector values, accelerate library-wide reference searches with HNSW,
and preserve the existing Python/NumPy clustering behavior. Remove every legacy
file-database runtime path, test fixture, migration branch, dependency reference, and
documentation reference.

## Constraints

- Production database files, logs, models, and application state remain on
  drive `F:` on the Windows host.
- PostgreSQL listens only on `127.0.0.1:5432`; network users reach Framewise
  through authenticated HTTPS on port 443.
- The existing Python two-stage clustering algorithm and its grouping behavior
  do not change.
- Automatic identity assignment and cluster suggestions retain their current
  representative-based scoring and reference-poisoning protections.
- The Windows host may be offline during implementation. Local development and
  tests must use an independent local PostgreSQL test database.
- There is no legacy file-database compatibility or fallback in the new application.

## Architecture

The API and workers connect through Psycopg 3 to PostgreSQL 17. Production uses
a least-privilege `framewise` role and database. Tests use a dedicated
`framewise_test` database; pytest creates a unique schema per test and drops
it afterward, allowing committed transactions, threads, and multiple
connections to remain isolated.

Two PostgreSQL extensions are required:

- `vector` provides `vector(512)`, cosine distance, and HNSW indexing.
- `pg_trgm` provides GIN-backed acceleration for the application's substring
  filename and person-name searches.

No other PostgreSQL extension is enabled. In particular,
`pg_stat_statements`, `pgcrypto`, and additional index extensions remain
out of scope until measurements demonstrate a need. These are PostgreSQL
extensions, not Codex plugins; the application requires no external Codex
plugin to run.

## Data Model

The three embedding-bearing columns use native single-precision pgvector
values:

| Table | Column | Type | Nullability |
| --- | --- | --- | --- |
| `faces` | `embedding` | `vector(512)` | nullable |
| `face_clusters` | `centroid` | `vector(512)` | nullable |
| `person_references` | `embedding` | `vector(512)` | nullable |

Application write boundaries accept NumPy arrays or numeric sequences, coerce
them to `float32`, require shape `(512,)`, reject non-finite values, and
L2-normalize embeddings before persistence. Database values convert directly
to `float32` NumPy arrays. Packed byte serialization and deserialization are
removed.

Bounding boxes remain durable data because hero generation re-crops source
frames, uploaded-reference thumbnails render a face overlay, and diagnostics
must be reproducible without rerunning detection:

| Table | Column | Type | Nullability |
| --- | --- | --- | --- |
| `faces` | `bbox` | `REAL[4]` | required |
| `person_references` | `bbox` | `REAL[4]` | nullable |

Database and application validation require exactly four finite values in
`[x1, y1, x2, y2]` order with `x2 > x1` and `y2 > y1`.

## Indexes

The baseline creates a partial HNSW index using `vector_cosine_ops` on
`faces.embedding` for rows eligible for reference search:

```sql
WHERE embedding IS NOT NULL
  AND quality_flags = 0
  AND ignored = false
```

The baseline also creates GIN trigram expression indexes for the normalized
video filename and person name expressions used by the current substring
queries. Existing relational, status, job-queue, content-address, and
foreign-key indexes remain.

No HNSW indexes are created on cluster centroids or reference embeddings until
an application query uses them. This avoids unused write and memory overhead.

## Reference Search

Reference-image search is the first pgvector-accelerated application path:

1. Load and validate the ready reference vectors.
2. Query the partial HNSW face index for a bounded candidate shortlist above
   the configured cosine floor.
3. Load the shortlisted vectors and metadata.
4. Recompute exact cosine scores with the existing NumPy functions.
5. Fold scores by video and apply the existing tiers, ranking, decoration, and
   result limits.
6. Set the existing truncation signal when the candidate ceiling is reached.

Approximation affects shortlist recall only; every returned candidate is
exactly re-ranked. The candidate ceiling is an explicit setting with a
documented production default and test coverage.

## Preserved Python Behavior

Batch clustering continues to load unassigned, usable face vectors in stable
face-ID order and invokes the existing two-stage NumPy algorithm. Cannot-link
constraints, medoid selection, centroid calculation, cluster creation, and
noise handling retain their current behavior.

Automatic assignment and cluster suggestions continue to compute KMeans-medoid
person representatives in Python. Reference embeddings remain excluded from
automatic assignment and opt in only for user-facing suggestions. Persisted
person representatives and HNSW-backed automatic assignment are explicitly
out of scope.

## PostgreSQL-Only Configuration

`FRAMEWISE_DATABASE_URL` is mandatory and must use the
`postgresql+psycopg://` dialect. Configuration rejects missing URLs and every
other dialect. Engine creation contains no legacy dialect branch or
database-specific PRAGMA handling.

API and worker startup fail before serving or claiming work when:

- PostgreSQL is unreachable;
- the database revision is not current;
- `vector` or `pg_trgm` is unavailable; or
- the configured URL uses another dialect.

`/api/health` performs a bounded database readiness query instead of returning
a static response. The Windows startup task waits for PostgreSQL readiness
before starting the API and workers. No unavailable-database path creates a
local database file.

## Migrations

The repository's historical dual-dialect Alembic revisions are replaced with
one PostgreSQL-only baseline revision because this deployment has no committed
video, face, or derived metadata to migrate. The baseline:

1. enables `vector` and `pg_trgm`;
2. creates the complete current relational schema;
3. uses `vector(512)` and `REAL[4]` for the new typed columns;
4. applies vector, trigram, relational, queue, and artifact indexes; and
5. records one new PostgreSQL baseline revision.

There are no batch-mode migrations, dialect checks, legacy file-database URL
examples, or legacy downgrade paths. The previous database file is retained only as a
timestamped deployment backup outside the active application and repository.

## Error Handling

- Invalid embedding dimensions, non-finite vectors, zero-norm vectors where a
  normalized embedding is required, and invalid bounding boxes fail validation
  before commit.
- Transient PostgreSQL connection failures are retried only at existing job
  boundaries, preserving lease fencing and attempt limits.
- Schema, extension, authentication, and invalid-data errors are terminal and
  logged with actionable messages.
- Reference-search failures preserve the existing failed-search state and do
  not return partial results as complete.
- PostgreSQL remains loopback-only and has no inbound firewall rule.

## Test Architecture

The full backend suite requires `FRAMEWISE_TEST_DATABASE_URL` targeting a
dedicated database whose name contains `test`. The test role must be able to
create and drop schemas in that database.

A session fixture verifies the test URL and required extensions. A function
fixture generates a collision-resistant schema name, creates it, supplies an
engine whose `search_path` targets that schema, creates the complete metadata,
and drops the schema with `CASCADE` after the test. Tests that spawn threads or
open new connections use the same schema-qualified URL.

Coverage includes:

- mandatory PostgreSQL URL and rejection of other dialects;
- baseline migration and required extensions;
- vector round trips, shape/finiteness validation, and cosine ordering;
- HNSW candidate retrieval, exact re-ranking, and truncation;
- `REAL[4]` bounding-box validation;
- unchanged clustering results against existing fixtures;
- reference-poisoning protections;
- concurrent job claiming, leases, source operations, and retries;
- trigram-backed filename and person-name search behavior;
- API database readiness health;
- a repository guard that rejects remaining legacy file-database references in source,
  tests, configuration, migrations, documentation, and dependency manifests.

Frontend tests remain database-independent. CI provisions PostgreSQL 17 with
pgvector and creates `framewise_test` before running backend tests.

## Windows Deployment

Deployment resumes only when the Windows host is online:

1. stop Framewise and take timestamped backups of the application and previous
   database file;
2. install PostgreSQL 17 under `F:\Framewise\postgres\17` with its cluster
   at `F:\Framewise\postgres\data`;
3. build/install the pgvector extension for that PostgreSQL installation and
   enable `pg_trgm`;
4. restrict `listen_addresses` and host authentication to loopback;
5. create least-privilege production and test roles/databases;
6. install the PostgreSQL-only Framewise build and run the baseline migration;
7. update the production environment and scheduled startup task;
8. recreate the `E:\P` source and enqueue its initial scan;
9. verify the scan crosses the former 60-second failure point, renews its
   PostgreSQL lease, commits discovered videos, and emits no lock errors;
10. verify authenticated HTTPS, database health, startup persistence, and CUDA
    inference.

The old package and timestamped database file provide deployment rollback.
Rollback means restoring the old application package together with its old
database; the new PostgreSQL-only build never falls back to the legacy database.

## Success Criteria

- No legacy file-database implementation, dependency, migration, deployment,
  test, configuration, or documentation traces remain in the active repository.
- Every backend test passes against isolated PostgreSQL schemas.
- Every frontend test and production build passes.
- Alembic creates a clean PostgreSQL database with `vector` and `pg_trgm`.
- Existing clustering behavior tests pass unchanged.
- Reference search uses the HNSW shortlist and exact re-ranking.
- The Windows deployment stores PostgreSQL data on `F:`, exposes only HTTPS
  to the LAN, completes a real source scan, and uses CUDA for face inference.

## References

- [pgvector](https://github.com/pgvector/pgvector)
- [pgvector Python and SQLAlchemy support](https://github.com/pgvector/pgvector-python)
- [PostgreSQL pg_trgm](https://www.postgresql.org/docs/17/pgtrgm.html)
- [PostgreSQL Windows installer](https://www.postgresql.org/download/windows/)
