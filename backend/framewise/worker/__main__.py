import os
import signal
import socket
import sys
from multiprocessing import Process

from framewise.config import get_settings
from framewise.db.session import make_engine
from framewise.worker.loop import run_forever
from framewise.worker import handlers  # noqa: F401 (registers NOOP handler)
from framewise.media import handlers as media_handlers  # noqa: F401 (media pipeline)
from framewise.faces import handlers as faces_handlers  # noqa: F401 (DETECT_FACES)


def _worker_id() -> str:
    # Unique per process so concurrent workers never share a lease/orphan id.
    return f"worker-{socket.gethostname()}-{os.getpid()}"


def _run_one() -> None:
    # Build the engine INSIDE the process (post-spawn): connections must never be
    # inherited across a fork/spawn boundary.
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    run_forever(make_engine(s.database_url), worker_id=_worker_id())


def main() -> None:
    n = max(1, int(os.environ.get("FRAMEWISE_WORKER_CONCURRENCY", "1")))
    if n == 1:
        _run_one()
        return
    procs = [Process(target=_run_one) for _ in range(n)]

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
    # Surface a crashed worker (e.g. DB unreachable) instead of exiting 0 silently.
    if any(p.exitcode for p in procs):
        sys.exit(1)


if __name__ == "__main__":
    main()
