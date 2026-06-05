import queue
import threading
from concurrent.futures import Future
from typing import Callable


class DBWriter:
    """Single writer thread draining a two-lane queue: control ops are always
    serviced before bulk ops. The thread is the ONLY writer to the DB."""

    def __init__(self) -> None:
        self._control: queue.Queue = queue.Queue()
        self._bulk: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._control.put(None)  # wake the loop
        self._thread.join(timeout=5)

    def submit_control(self, fn: Callable[[], object]) -> Future:
        return self._submit(self._control, fn)

    def submit_bulk(self, fn: Callable[[], object]) -> Future:
        return self._submit(self._bulk, fn)

    def _submit(self, q: queue.Queue, fn: Callable[[], object]) -> Future:
        fut: Future = Future()
        q.put((fn, fut))
        return fut

    def _run(self) -> None:
        while not self._stop.is_set():
            item = self._drain_one()
            if item is None:
                continue
            fn, fut = item
            try:
                fut.set_result(fn())
            except Exception as exc:  # noqa: BLE001
                fut.set_exception(exc)

    def _drain_one(self):
        # control lane has priority
        try:
            item = self._control.get_nowait()
            return None if item is None else item
        except queue.Empty:
            pass
        try:
            return self._bulk.get(timeout=0.05)
        except queue.Empty:
            return None
