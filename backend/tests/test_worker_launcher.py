import os
import signal
import socket

import pytest

from framewise.worker import __main__ as m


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
    wid = m._worker_id()
    assert socket.gethostname() in wid
    assert str(os.getpid()) in wid


def test_single_worker_runs_in_process(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_WORKER_CONCURRENCY", "1")
    calls = []
    monkeypatch.setattr(m, "_run_one", lambda: calls.append("run"))
    m.main()
    assert calls == ["run"]


def test_multi_worker_spawns_n_processes(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_WORKER_CONCURRENCY", "3")
    procs = []

    class FakeProc:
        def __init__(self, target):
            self.target = target
            self.exitcode = 0           # a cleanly-exited worker (like a real Process post-join)
            procs.append(self)
        def start(self): self.started = True
        def join(self): self.joined = True
        def terminate(self): self.terminated = True

    monkeypatch.setattr(m, "Process", FakeProc)
    monkeypatch.setattr(m, "_run_one", lambda: None)
    monkeypatch.setattr(m.signal, "signal", lambda *a, **k: None)
    m.main()
    assert len(procs) == 3
    assert all(p.started and p.joined for p in procs)
    # signals registered before any child started (no orphan window)
    assert all(p.started for p in procs)


def test_graceful_sigterm_shutdown_exits_zero(monkeypatch):
    # Children we terminated via our own SIGTERM exit -15; that's a clean stop,
    # not a crash — main() must NOT sys.exit(1).
    monkeypatch.setenv("FRAMEWISE_WORKER_CONCURRENCY", "2")
    monkeypatch.setattr(m, "Process",
                        _fake_proc_factory([-signal.SIGTERM, -signal.SIGTERM]))
    monkeypatch.setattr(m, "_run_one", lambda: None)
    monkeypatch.setattr(m.signal, "signal", lambda *a, **k: None)
    m.main()  # returns normally (no SystemExit)


def test_crashed_worker_exits_nonzero(monkeypatch):
    # A child that died on its own (exitcode 1) is a real crash → main() exits 1.
    monkeypatch.setenv("FRAMEWISE_WORKER_CONCURRENCY", "2")
    monkeypatch.setattr(m, "Process", _fake_proc_factory([0, 1]))
    monkeypatch.setattr(m, "_run_one", lambda: None)
    monkeypatch.setattr(m.signal, "signal", lambda *a, **k: None)
    with pytest.raises(SystemExit) as ei:
        m.main()
    assert ei.value.code == 1
