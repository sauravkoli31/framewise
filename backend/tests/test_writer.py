import threading
import pytest
from framewise.jobs.writer import DBWriter


def test_control_ops_preempt_bulk_and_all_run_serially():
    order = []
    lock = threading.Lock()

    def record(tag):
        def fn():
            with lock:
                order.append(tag)
        return fn

    w = DBWriter()
    w.start()
    # enqueue many bulk first, then one control; control must not be starved
    for i in range(5):
        w.submit_bulk(record(f"bulk{i}"))
    done = w.submit_control(record("control"))
    done.result(timeout=5)
    w.stop()
    assert "control" in order
    # control was submitted after bulk0 but should appear no later than bulk4
    assert order.index("control") <= order.index("bulk4") + 1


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
