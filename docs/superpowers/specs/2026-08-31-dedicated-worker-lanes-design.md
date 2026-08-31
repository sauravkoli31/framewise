# Dedicated Sampling and Detection Worker Lanes

**Date:** 2026-08-31  
**Status:** Proposed  
**Scope:** Backend queue selection, Docker Compose worker topology, tests, and Windows rollout

## Problem

Framewise currently runs one `python -m framewise.worker` process because
`worker_concurrency` defaults to `1` and production does not override it. The
priority change (`DETECT_FACES=30`, `SAMPLE_FRAMES=40`) makes the stages run
depth-first, but one process still executes them sequentially. Production
evidence showed zero overlapping sample/detect intervals.

Setting shared concurrency to `2` is insufficient. Both processes consume the
same strict-priority queue, so both may claim detection work. That does not
guarantee one CPU sampling lane and one GPU detection lane, and it can create
multiple blocked requests against the synchronous single-process ML service.

## Goals

- Run one general/media worker and one face-detection worker concurrently.
- Guarantee that the general worker never claims `DETECT_FACES`.
- Guarantee that the detection worker claims only `DETECT_FACES`.
- Keep exactly one detection worker process by default.
- Preserve the existing single all-purpose worker behavior outside the new
  Compose topology.
- Let sampling continue when the remote ML service is unavailable.
- Preserve PostgreSQL lease fencing, retry behavior, and orphan recovery.

## Non-Goals

- Parallel GPU inference or multiple ML-service processes.
- A general-purpose administrator-configurable queue routing language.
- Moving reclustering, reference matching, or source operations to additional
  dedicated services.
- Changing job priorities or the database schema.
- Changing the frontend.

## Architecture

Add a worker role setting with three values:

- `all` (default): current behavior; may claim every eligible job.
- `general`: may claim every eligible job except `DETECT_FACES`.
- `detect`: may claim only `DETECT_FACES`.

The default remains `all` so local development, tests, and existing deployments
do not silently lose job types. Docker Compose explicitly assigns `general` to
the existing `worker` service and adds one `detect-worker` service assigned
`detect`. Both use `worker_concurrency=1`.

Queue selection gains an optional include set in addition to its existing
exclude set. The SQL claim remains one atomic PostgreSQL
`UPDATE ... WHERE id=(SELECT ... FOR UPDATE SKIP LOCKED) RETURNING` statement.
The include predicate restricts the detection lane; the exclude predicate
restricts the general lane and continues to pause detection when remote ML
health is down.

## Components and Data Flow

### Configuration

`framewise.config.Settings` receives a validated `worker_role` field with the
literal values `all`, `general`, and `detect`. Invalid values fail worker startup
instead of falling back to unrestricted consumption.

### Role policy

A small worker-role module converts a role into static include/exclude sets:

- `all`: no static include or exclusion.
- `general`: exclude `{DETECT_FACES}`.
- `detect`: include `{DETECT_FACES}`.

The role policy stays separate from queue SQL and remote-health policy so each
unit is testable in isolation.

### Worker loop

Each worker process resolves its role once at startup. On every tick it combines
the static role policy with the existing dynamic ML-health exclusion. A detect
worker with unhealthy remote ML claims nothing and sleeps; the general worker
continues sampling and processing all non-detection jobs.

### Queue claim

`claim_next` accepts `include_types` and `exclude_types`. When an include set is
present, only those job types are eligible. Exclusions are applied afterward.
An empty effective set returns no job. Priority and FIFO ordering remain
unchanged within each lane.

### Compose topology

The existing `worker` service becomes the general lane. A `detect-worker`
service uses the same app image, database, data directory, media mounts, remote
ML URI/token, security options, and DB health check. It differs only by
`FRAMEWISE_WORKER_ROLE=detect`; the general service uses
`FRAMEWISE_WORKER_ROLE=general`.

The ML service remains a single process. Only one detect worker sends it work,
preventing accidental concurrent inference requests.

## Failure and Recovery Behavior

- If ML is unavailable, the detect lane releases or skips detection work through
  the existing health logic. The general lane continues sampling.
- If either worker exits mid-job, the existing lease fencing and orphan recovery
  apply independently because worker IDs remain process-unique.
- Reclustering stays on the general lane and retains its PostgreSQL advisory
  lock. It may temporarily pause sampling, but cannot pause active detection.
- A malformed worker role prevents that worker from starting, making topology
  errors visible rather than allowing unrestricted claims.

## Testing

1. Configuration tests accept all three roles and reject unknown roles.
2. Pure role-policy tests lock the include/exclude sets.
3. Queue tests prove include-only claims, exclusion claims, combined filters,
   priority ordering within a lane, and no double claim under concurrency.
4. Worker-loop tests prove an unhealthy ML remote pauses the detect lane but not
   the general lane.
5. A PostgreSQL integration test seeds one sampling and one detection job, then
   claims them from separate general/detect connections and proves each lane
   receives only its assigned type.
6. Docker Compose validation proves both worker services exist with concurrency
   `1` and the correct roles.
7. Full backend tests and Docker smoke checks pass before deployment.

## Windows Rollout

1. Build an immutable app image containing the effective `/app/backend` source.
2. Back up the Windows Compose file.
3. Add the role environment to the existing worker and add `detect-worker`.
4. Stop the old single worker, transactionally requeue only its owned running
   job, and start both lanes.
5. Leave API, PostgreSQL, ML service, Caddy, media, and application data intact
   unless the new backend image also requires the API to be refreshed.
6. Verify two distinct worker IDs, one running/claiming detection and the other
   running/claiming non-detection work.
7. Measure a positive overlap between a `SAMPLE_FRAMES` interval and a
   `DETECT_FACES` interval in live PostgreSQL history.

## Rollback

Restore the backed-up Compose file, stop/remove `detect-worker`, and recreate the
original single worker image. Before restarting it, transactionally requeue only
jobs owned by the two stopped lane worker IDs. No database downgrade is needed
because this design adds no schema migration.

## Acceptance Criteria

- Production shows one general worker process and one detect worker process.
- A running detection job does not prevent a sampling job from running.
- Live job history contains at least one overlapping sample/detect interval.
- No general worker ID owns a `DETECT_FACES` job.
- No detect worker ID owns a non-`DETECT_FACES` job.
- API, PostgreSQL, ML service, and frontend remain healthy.
