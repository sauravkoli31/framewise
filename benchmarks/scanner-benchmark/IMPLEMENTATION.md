# Mounted SMB Scanner Benchmark Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an isolated UI benchmark that scans an already-mounted SMB directory with Rust first and equivalent Python second, streaming comparable metadata-only diagnostics.

**Architecture:** A loopback-only Python standard-library server launches two standalone scanner processes sequentially and streams their common JSON-lines protocol to a dependency-free browser UI over SSE. Both scanners use an equivalent bounded-worker traversal, fixed-size latency histograms, and bounded diagnostics; the server samples both child processes with the same mechanism.

**Tech Stack:** Python 3.12+ standard library, Rust 1.89 with `serde`/`serde_json`, HTML5, CSS, browser JavaScript, Server-Sent Events, Python `unittest`, Cargo tests.

**Spec:** `benchmarks/scanner-benchmark/DESIGN.md`

## Global Constraints

- Create or modify files only below `benchmarks/scanner-benchmark/`.
- Scanners are read-only and never open video contents.
- Accept only an absolute, existing, readable directory path.
- Bind the HTTP server only to `127.0.0.1`.
- Rust always runs before Python with identical configuration.
- Do not follow directory symlinks.
- Keep errors, slow paths, latency state, and live history bounded.
- Do not claim the ordered run is cache-neutral.

---

### Task 1: Python scanner and protocol

**Files:**
- Create: `benchmarks/scanner-benchmark/python/scanner.py`
- Create: `benchmarks/scanner-benchmark/tests/test_python_scanner.py`

**Interfaces:**
- Produces: CLI arguments `--path`, `--workers`, `--extensions`, `--progress-ms`.
- Produces: stdout JSON-lines events `started`, `progress`, `slow_path`, `error`, and `completed`.
- Produces: `parse_extensions(raw: str) -> frozenset[str]` and `scan(config: ScanConfig, emit: Callable) -> dict`.

- [ ] Write failing unit tests proving extension normalization, hidden/junk pruning, symlink avoidance, exact matching-file counts and bytes, and required completion-event keys.
- [ ] Run `python3 -m unittest discover -s benchmarks/scanner-benchmark/tests -p 'test_python_scanner.py' -v` and confirm failure because the scanner module does not exist.
- [ ] Implement `ScanConfig`, thread-safe counters, fixed histogram buckets, bounded top-N slow paths/errors, and a worker-pool traversal. Use `os.scandir`; call `DirEntry.stat(follow_symlinks=False)` exactly once only for matching video files.
- [ ] Implement periodic progress emission and a final completion event with this stable metrics shape:

```python
{
    "directories_queued": 0, "directories_completed": 0,
    "directories_skipped": 0, "directories_failed": 0,
    "entries": 0, "videos": 0, "metadata_ok": 0, "metadata_failed": 0,
    "bytes": 0, "queue_depth": 0, "active_workers": 0,
    "elapsed_seconds": 0.0, "entries_per_second": 0.0,
    "videos_per_second": 0.0,
    "directory_latency_ms": {"p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0},
    "metadata_latency_ms": {"p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0},
}
```

- [ ] Re-run the focused tests and confirm they pass.

### Task 2: Equivalent Rust scanner

**Files:**
- Create: `benchmarks/scanner-benchmark/rust-scanner/Cargo.toml`
- Create: `benchmarks/scanner-benchmark/rust-scanner/src/main.rs`

**Interfaces:**
- Consumes: the same four CLI flags and behavioral rules as Task 1.
- Produces: the same JSON-lines event and metrics keys as Task 1.

- [ ] Add Rust unit tests first for extension normalization, skip rules, histogram percentiles, symlink avoidance, and fixture-tree aggregate metrics.
- [ ] Run `cargo test --manifest-path benchmarks/scanner-benchmark/rust-scanner/Cargo.toml` and confirm compilation/test failure before implementation.
- [ ] Implement argument validation, shared traversal state using `Mutex` + `Condvar`, worker threads, one metadata call per matching video, fixed histogram buckets, bounded diagnostics, periodic progress, and JSON-lines emission through `serde_json`.
- [ ] Run Cargo tests and `cargo clippy --manifest-path benchmarks/scanner-benchmark/rust-scanner/Cargo.toml -- -D warnings`; confirm both pass.

### Task 3: Cross-language contract tests

**Files:**
- Create: `benchmarks/scanner-benchmark/tests/test_scanner_contract.py`

**Interfaces:**
- Consumes: Python scanner CLI and Cargo-built Rust scanner CLI.
- Produces: proof that semantic counters and event schemas match on one fixture tree.

- [ ] Write a contract test that creates videos, non-videos, nested directories, hidden/junk directories, and a directory symlink; run both scanners with two workers; parse JSON lines; and compare final counters while excluding timing/order fields.
- [ ] Run the test and confirm it initially exposes any schema or semantic mismatch.
- [ ] Correct scanner implementations without weakening the contract assertion.
- [ ] Re-run the contract test and confirm it passes.

### Task 4: Loopback orchestrator and process measurement

**Files:**
- Create: `benchmarks/scanner-benchmark/server.py`
- Create: `benchmarks/scanner-benchmark/tests/test_server.py`

**Interfaces:**
- Produces: `RunManager.start(config)`, `RunManager.cancel()`, `RunManager.snapshot()`, `RunManager.events_after(sequence)`.
- Produces: HTTP routes specified in `DESIGN.md`.
- Consumes: scanner JSON lines and samples child `%CPU`/RSS with `ps -o %cpu=,rss= -p <pid>`.

- [ ] Write failing tests for absolute/readable directory validation, 409-style single-run exclusion, Rust-first/Python-second command order, cancellation preventing Python launch, bounded event history, and JSON result serialization.
- [ ] Run the focused server tests and confirm failure because `server.py` does not exist.
- [ ] Implement immutable validated `RunConfig`, bounded `EventBus`, per-lane state, sequential subprocess orchestration, stdout/stderr readers, process sampling, graceful cancellation, and snapshot/result generation.
- [ ] Implement the six API routes plus local static asset serving with `ThreadingHTTPServer`; reject traversal in asset paths and cap request bodies.
- [ ] Re-run server tests and confirm they pass.

### Task 5: Live diagnostic UI

**Files:**
- Create: `benchmarks/scanner-benchmark/web/index.html`
- Create: `benchmarks/scanner-benchmark/web/styles.css`
- Create: `benchmarks/scanner-benchmark/web/app.js`
- Create: `benchmarks/scanner-benchmark/tests/test_web_assets.py`

**Interfaces:**
- Consumes: HTTP/SSE interface from Task 4.
- Produces: accessible Rust-first/Python-second live benchmark UI and JSON download.

- [ ] Write static contract tests that require labeled path/workers/extensions controls, Start/Cancel/Export actions, two scanner lanes, metric regions with ARIA live status, no remote assets, and JavaScript references to every API route it uses.
- [ ] Run the focused asset tests and confirm failure because web assets do not exist.
- [ ] Implement the storage-diagnostics visual system, responsive layout, visible keyboard focus, reduced-motion handling, two-lane timeline, matched metric panels, SVG throughput traces, latency bars, slow-path/error tables, cache-order warning, and terminal comparison ratios.
- [ ] Implement form validation, POST start/cancel, SSE reconnect with snapshot recovery, bounded browser histories, DOM-safe text rendering, and client-side JSON export.
- [ ] Re-run asset tests and confirm they pass.

### Task 6: Launcher, documentation, and end-to-end verification

**Files:**
- Create: `benchmarks/scanner-benchmark/run.py`
- Create: `benchmarks/scanner-benchmark/README.md`
- Create: `benchmarks/scanner-benchmark/tests/test_smoke.py`
- Create: `benchmarks/scanner-benchmark/.gitignore`

**Interfaces:**
- Produces: `python3 benchmarks/scanner-benchmark/run.py` build-and-run command.
- Consumes: all components from Tasks 1–5.

- [ ] Write a failing smoke test that builds Rust, launches the server on an ephemeral loopback port, checks health, starts a fixture scan, consumes events until completion, and validates Rust-before-Python timestamps plus matching counts.
- [ ] Run the smoke test and confirm failure because the launcher/readiness behavior is absent.
- [ ] Implement a launcher that runs Cargo build only when the binary is missing or Rust source is newer, then starts the server and prints its URL. Add `--port` and `--no-build` for tests without exposing a non-loopback host option.
- [ ] Document prerequisites, mounted SMB examples, run instructions, every metric, cancellation, cache-order bias, privacy/safety behavior, and troubleshooting.
- [ ] Ignore only Rust `target/`, Python caches, and local exported benchmark results within this benchmark folder.
- [ ] Run the full Python suite, Cargo tests, Cargo clippy, and the end-to-end smoke test.
- [ ] Start the real server on loopback, run both scanners against the generated fixture, inspect the UI at desktop and mobile widths, and correct any visible overflow, contrast, runtime, or event-rendering defect.
- [ ] Verify `git status --short` shows no production-code modifications and inspect the complete benchmark-folder diff.

