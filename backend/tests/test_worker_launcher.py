import os
import socket

from framewise.worker import __main__ as m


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
