import os
import pickle
import signal
import socket

import pytest

from framewise.worker import launcher as L


def _fake_proc_factory(exitcodes):
    """Build a FakeProc class that hands successive exitcodes to instances."""
    it = iter(exitcodes)

    class FakeProc:
        def __init__(self, target):
            self.target = target
            self.exitcode = next(it)
        def start(self): self.started = True
        def join(self): self.joined = True
        def terminate(self): self.terminated = True

    return FakeProc


def test_worker_id_has_host_and_pid():
    wid = L.worker_id()
    assert socket.gethostname() in wid
    assert str(os.getpid()) in wid


def test_run_one_is_spawn_picklable():
    # Regression: the spawn start method (macOS default) pickles the Process
    # target by qualified name and re-imports it in the child. A target in
    # `__main__` (python -m framewise.worker) fails to unpickle there. run_one
    # must live in an importable module so this round-trip succeeds.
    restored = pickle.loads(pickle.dumps(L.run_one))
    assert restored is L.run_one


def test_single_worker_runs_in_process(monkeypatch):
    calls = []
    monkeypatch.setattr(L, "run_one", lambda: calls.append("run"))
    L.run(1)
    assert calls == ["run"]


def test_multi_worker_spawns_n_processes(monkeypatch):
    monkeypatch.setattr(L, "Process", _fake_proc_factory([0, 0, 0]))
    monkeypatch.setattr(L, "run_one", lambda: None)
    monkeypatch.setattr(L.signal, "signal", lambda *a, **k: None)
    L.run(3)  # returns normally (all children clean)


def test_graceful_sigterm_shutdown_exits_zero(monkeypatch):
    # Children we terminated via our own SIGTERM exit -15; a clean stop, not a
    # crash — run() must NOT sys.exit(1).
    monkeypatch.setattr(L, "Process",
                        _fake_proc_factory([-signal.SIGTERM, -signal.SIGTERM]))
    monkeypatch.setattr(L, "run_one", lambda: None)
    monkeypatch.setattr(L.signal, "signal", lambda *a, **k: None)
    L.run(2)


def test_crashed_worker_exits_nonzero(monkeypatch):
    # A child that died on its own (exitcode 1) is a real crash → run() exits 1.
    monkeypatch.setattr(L, "Process", _fake_proc_factory([0, 1]))
    monkeypatch.setattr(L, "run_one", lambda: None)
    monkeypatch.setattr(L.signal, "signal", lambda *a, **k: None)
    with pytest.raises(SystemExit) as ei:
        L.run(2)
    assert ei.value.code == 1
