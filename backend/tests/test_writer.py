import time
import threading
import pytest
from framewise.jobs.writer import DBWriter


def test_control_ops_preempt_bulk_and_all_run_serially():
    """Deterministic preemption proof.

    Submit one *slow* bulk item first so the writer thread is occupied for
    ~50 ms.  While it is busy, enqueue additional bulk items AND one control
    op.  When the writer finishes the slow item it checks the control lane
    before the bulk lane, so control must appear in the log before the last
    bulk item that was pending when the control was submitted.
    """
    order = []
    lock = threading.Lock()

    def record(tag):
        def fn():
            with lock:
                order.append(tag)
        return fn

    def slow_bulk():
        time.sleep(0.05)  # occupy writer for ~50 ms
        with lock:
            order.append("bulk_slow")

    w = DBWriter()
    w.start()

    # Slow item starts immediately — writer thread is now busy for ~50 ms.
    w.submit_bulk(slow_bulk)

    # Give the writer a moment to pick up the slow item before we queue more.
    time.sleep(0.005)

    # Enqueue several more bulk items and one control while writer is occupied.
    for i in range(3):
        w.submit_bulk(record(f"bulk_later_{i}"))
    done = w.submit_control(record("control"))

    # Wait for control to finish (it must have been serviced already).
    done.result(timeout=5)
    w.stop()

    assert "control" in order
    assert "bulk_later_2" in order
    # Control must run before the last pending bulk item (deterministic).
    assert order.index("control") < order.index("bulk_later_2")


def test_exceptions_propagate_through_the_future():
    w = DBWriter()
    w.start()

    def boom():
        raise ValueError("kaboom")

    fut = w.submit_control(boom)
    with pytest.raises(ValueError, match="kaboom"):
        fut.result(timeout=5)
    w.stop()


def test_all_writes_run_on_a_single_thread():
    w = DBWriter()
    w.start()
    seen_threads = set()
    lock = threading.Lock()

    def record():
        with lock:
            seen_threads.add(threading.get_ident())

    futs = [w.submit_bulk(record) for _ in range(20)]
    for f in futs:
        f.result(timeout=5)
    w.stop()
    assert len(seen_threads) == 1  # exactly one writer thread executed everything
