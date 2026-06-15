from framewise.contracts.enums import JobType
from framewise.faces.backends import MlConfig
from framewise.worker.health import RemoteHealth, exclude_for, refresh_if_due

LOCAL = MlConfig("local", "", "", 60.0, 16)
REMOTE = MlConfig("remote", "http://gpu:8001", "tok", 60.0, 16)


def test_exclude_only_when_remote_and_unhealthy():
    assert exclude_for(LOCAL, RemoteHealth(healthy=False)) == set()
    assert exclude_for(REMOTE, RemoteHealth(healthy=True)) == set()
    assert exclude_for(REMOTE, RemoteHealth(healthy=False)) == {JobType.DETECT_FACES}


def test_refresh_respects_ttl_and_updates():
    h = RemoteHealth(healthy=True, last_checked=100.0)
    pings = []

    def fake_ping(cfg):
        pings.append(cfg)
        return (False, "boom")

    # healthy TTL 30s — at t=120 (only 20s later) no ping
    refresh_if_due(REMOTE, h, now=120.0, ping=fake_ping, healthy_ttl=30, unhealthy_ttl=5)
    assert pings == [] and h.healthy is True
    # at t=131 (31s later) it pings and flips unhealthy
    refresh_if_due(REMOTE, h, now=131.0, ping=fake_ping, healthy_ttl=30, unhealthy_ttl=5)
    assert len(pings) == 1 and h.healthy is False and h.last_error == "boom"
    assert h.last_checked == 131.0
    # now unhealthy TTL 5s — at t=137 (6s later) it pings again
    refresh_if_due(REMOTE, h, now=137.0, ping=fake_ping, healthy_ttl=30, unhealthy_ttl=5)
    assert len(pings) == 2
