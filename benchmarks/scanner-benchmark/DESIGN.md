# Mounted SMB Scanner Benchmark Design

**Status:** Proposed
**Date:** 2026-08-29

## Purpose

Build an isolated, read-only benchmark that compares equivalent Rust and Python
directory scanners against a user-supplied, already-mounted SMB filesystem path.
The benchmark measures directory enumeration and matching-video metadata only.
It does not read video contents, hash files, access the application database, or
run any ML workload.

Everything created for this feature lives under `benchmarks/scanner-benchmark/`.
No production backend or frontend files are imported or modified.

## User Flow

1. Start the local benchmark server with one documented command.
2. Open the local UI served on `127.0.0.1`.
3. Enter an absolute mounted filesystem path, such as `/Volumes/media`.
4. Select a bounded worker count and optionally edit the video extensions.
5. Start the benchmark.
6. The Rust scanner runs to completion first.
7. The Python scanner then runs with the same path, workers, extensions, skip
   rules, and progress interval.
8. Live metrics and diagnostic events remain visible for both implementations.
9. Export the complete result as JSON if desired.

The UI explicitly labels Rust as the cold-cache run and Python as the likely
warm-cache run. It does not claim that a single sequential run isolates language
performance from operating-system, SMB-client, or NAS caching.

## Architecture

The system has four isolated components:

- `server.py`: loopback-only HTTP orchestrator. It validates requests, launches
  scanners sequentially, samples child-process resource usage, stores one active
  benchmark in memory, relays progress through Server-Sent Events, supports
  cancellation, and exposes the finished JSON result.
- `python/scanner.py`: standalone Python scanner process. It performs bounded
  concurrent directory traversal and emits newline-delimited JSON events.
- `rust-scanner/`: standalone Rust binary implementing the same scan contract.
  It uses a bounded native thread pool and emits the same event schema.
- `web/`: dependency-free HTML, CSS, and JavaScript diagnostic interface.

Both scanner processes are measured externally by the same orchestrator so UI
server resource use is excluded and CPU/RSS sampling is consistent.

## Scanner Contract

Each scanner accepts:

```text
--path <absolute-mounted-path>
--workers <1..64>
--extensions <comma-separated-lowercase-extensions>
--progress-ms <positive-integer>
```

Each scanner writes one JSON object per stdout line. Stderr is captured as a
diagnostic stream and never mixed into the machine-readable protocol.

Event types:

- `started`: normalized configuration and monotonic start timestamp.
- `progress`: cumulative counters, queue depth, active workers, elapsed time,
  recent throughput, and aggregated latency values.
- `slow_path`: bounded diagnostic record for an unusually slow directory read
  or matching-file metadata call.
- `error`: path, operation, OS error kind/code, and human-readable message.
- `completed`: final counters, latency distribution, elapsed time, and status.

The orchestrator adds sampled process CPU percentage and current/peak RSS to
each implementation's timeline. Scanner events never include file contents.

## Equivalent Traversal Algorithm

The comparison uses equivalent behavior rather than comparing a concurrent Rust
scanner with a serial Python scanner.

1. Validate the root without following a directory symlink.
2. Put the root in a bounded shared directory queue.
3. Run the configured number of blocking filesystem workers.
4. Enumerate each directory once.
5. Do not follow directory symlinks.
6. Prune hidden directories and these known junk names:
   `@eaDir`, `#recycle`, `$RECYCLE.BIN`, `lost+found`, `.Trash`, `.Trashes`,
   `.Spotlight-V100`, and `.fseventsd`.
7. Count every visible directory entry.
8. Filter regular files by case-insensitive configured extension.
9. For each matching video, retrieve metadata exactly once and aggregate size,
   modification-time availability, latency, and errors.
10. Continue after entry-level or subtree errors while recording them.
11. Finish when the queue is empty and no worker is processing a directory.

Traversal order is intentionally unspecified because concurrent completion order
differs across runtimes and does not affect aggregate results.

## Measurements

For each implementation the benchmark records:

- wall-clock elapsed time;
- directories queued, completed, skipped, and failed;
- total visible entries and matching video files;
- successful and failed metadata calls;
- aggregate matching-video byte size;
- entries per second, videos per second, and metadata GiB per second;
- directory-read and file-metadata latency p50, p95, p99, and maximum;
- process CPU samples, current RSS, and peak RSS;
- current directory queue depth and active workers;
- bounded slow-path samples and bounded error samples;
- scanner exit code, cancellation state, and protocol errors.

Latency distributions use bounded histograms rather than retaining one sample per
file. Error and slow-path collections have fixed caps, with dropped-record counts,
so benchmark memory remains bounded for very large shares.

## UI Design

The UI is a responsive storage-diagnostics console with deep blue-gray surfaces,
cool cyan active-I/O accents, amber latency signals, and restrained red errors.
It uses system fonts only and loads no remote assets.

The primary visual is a shared two-lane timeline showing Rust running, Python
waiting, the transition between scanners, and completion. Matched metric panels
keep both implementations in the same column order. Additional panels show:

- live throughput history;
- current queue and worker activity;
- metadata-latency distribution;
- slowest observed paths;
- structured filesystem and process errors;
- final absolute values and Rust/Python ratios.

Controls are limited to mounted path, worker count, extensions, Start, Cancel,
and Export JSON. Keyboard focus is visible, status is not conveyed by color
alone, reduced-motion preferences are respected, and the layout collapses for
small screens.

## HTTP Interface

- `GET /`: benchmark UI.
- `GET /assets/<name>`: local static CSS and JavaScript.
- `POST /api/runs`: validate input and start the Rust-then-Python sequence.
- `GET /api/runs/current`: current snapshot for reload recovery.
- `GET /api/runs/current/events`: Server-Sent Events stream.
- `POST /api/runs/current/cancel`: terminate the active scanner and prevent the
  next scanner from starting.
- `GET /api/runs/current/result`: complete JSON result.
- `GET /api/health`: server/build readiness, including Rust binary availability.

Only one benchmark may run at a time. A conflicting start returns HTTP 409.

## Safety and Failure Handling

- The server binds to `127.0.0.1` by default and provides no remote bind option.
- Paths must be absolute, exist, be directories, and be readable.
- The scanners make no write, delete, mount, authentication, database, or video
  content calls.
- Symlinked directories are never followed.
- Cancellation first requests graceful termination, then kills a child that does
  not exit within a short timeout.
- A Rust build or launch failure is shown in the Rust lane; Python does not start
  automatically after such an infrastructure failure because the requested
  ordered comparison would be incomplete.
- A completed Rust scan containing ordinary filesystem errors still proceeds to
  Python, allowing both implementations to encounter and report the same share.
- Unexpected scanner output is preserved as a bounded protocol diagnostic.
- Browser disconnects do not cancel a run; reconnecting loads the latest snapshot.

## Build and Run Interface

One launcher command builds the Rust binary when necessary and starts the local
server:

```sh
python3 benchmarks/scanner-benchmark/run.py
```

The launcher prints the loopback URL. It does not mount SMB shares or open a
browser automatically. The README documents macOS mounted-share examples and
the limitation that cold-cache control is outside the benchmark's authority.

## Testing

- Python unit tests cover extension parsing, skip rules, traversal counters,
  unreadable subtrees, bounded diagnostics, and JSON event shape.
- Rust unit tests cover the equivalent rules and counters.
- Contract tests run both scanners over the same generated fixture tree and
  assert matching semantic results, ignoring traversal order and timing.
- Server tests cover validation, Rust-first sequencing, Python transition,
  cancellation, subprocess failure, SSE snapshots, and result export.
- UI checks cover start validation, live-event rendering, terminal states,
  comparison math, cancellation, and narrow-screen layout.
- A local smoke test runs the complete server and both scanners against a small
  generated fixture directory without touching production code.

## Non-goals

- Mounting SMB shares or accepting SMB credentials.
- Clearing operating-system, SMB-client, or NAS caches.
- Hashing or opening video contents.
- Updating Framewise's application database or job queue.
- ML inference, frame extraction, probing, or thumbnail generation.
- Claiming that a single Rust-first run is a cache-neutral language benchmark.

