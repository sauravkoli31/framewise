"""Worker process launcher.

Lives in a real importable module (NOT `__main__`) so `multiprocessing`'s
`spawn` start method (the macOS default) can re-import the `run_one` target in
each child process. A target defined in `__main__` (i.e. `python -m
framewise.worker`) can't be unpickled by a spawned child, which fails with
`AttributeError: Can't get attribute '...' on <module '__main__'>`.

The handler-registration imports below run on every (re-)import of this module,
including in each spawned child, so HANDLERS is populated in every worker."""
import os
import signal
import socket
import sys
from multiprocessing import Process

from framewise.config import get_settings
from framewise.db.session import make_engine
from framewise.worker.loop import run_forever
from framewise.worker.roles import filters_for_role
from framewise.worker import handlers  # noqa: F401 (registers NOOP handler)
from framewise.media import handlers as media_handlers  # noqa: F401 (media pipeline)
from framewise.faces import handlers as faces_handlers  # noqa: F401 (DETECT_FACES)
from framewise.faces import reference_handler  # noqa: F401 (EMBED_REFERENCE)
from framewise.faces import reference_search_handler  # noqa: F401 (MATCH_REFERENCE)
from framewise.sources import rebuild_handler  # noqa: F401 (REBUILD_SOURCE orchestrator)


def worker_id() -> str:
    # Unique per process so concurrent workers never share a lease/orphan id.
    return f"worker-{socket.gethostname()}-{os.getpid()}"


def run_one() -> None:
    # Build the engine INSIDE the process (post-spawn): connections must never be
    # inherited across a fork/spawn boundary.
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    include_types, exclude_types = filters_for_role(s.worker_role)
    run_forever(
        make_engine(s.database_url),
        worker_id=worker_id(),
        include_types=include_types,
        exclude_types=exclude_types,
    )


def run(concurrency: int) -> None:
    n = max(1, concurrency)
    if n == 1:
        run_one()
        return
    procs = [Process(target=run_one) for _ in range(n)]

    def _terminate(*_):  # noqa: ANN001
        for p in procs:
            p.terminate()

    # Register signal handlers BEFORE starting children so a SIGINT/SIGTERM in
    # the start window terminates them rather than orphaning them.
    signal.signal(signal.SIGINT, _terminate)
    signal.signal(signal.SIGTERM, _terminate)
    for p in procs:
        p.start()
    for p in procs:
        p.join()
    # Surface a CRASHED worker (e.g. DB unreachable) but treat children we
    # terminated via our own SIGINT/SIGTERM (exitcode -2/-15) as a clean stop,
    # so a supervisor doesn't read graceful shutdown as a crash-restart trigger.
    _clean = {0, -signal.SIGINT, -signal.SIGTERM}
    if any(p.exitcode not in _clean for p in procs):
        sys.exit(1)
