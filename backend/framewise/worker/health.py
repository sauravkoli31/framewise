"""In-memory remote-health state for the worker, plus the pure decisions that
gate GPU work. The worker keeps one RemoteHealth, refreshes it on a TTL (~30s
healthy / ~5s unhealthy), and excludes DETECT_FACES while a configured remote
is down — so videos queue at DETECTING instead of failing."""
from dataclasses import dataclass

from framewise.contracts.enums import JobType


@dataclass
class RemoteHealth:
    healthy: bool = True
    last_checked: float = 0.0
    last_error: str | None = None


def ping_remote(cfg, timeout: float = 5.0) -> tuple[bool, str | None]:
    """GET {remote_uri}/healthz. Returns (healthy, error)."""
    import httpx
    try:
        with httpx.Client(timeout=timeout) as client:
            client.get(f"{cfg.remote_uri.rstrip('/')}/healthz").raise_for_status()
        return True, None
    except Exception as e:  # noqa: BLE001 — any failure means unhealthy
        return False, str(e)


def refresh_if_due(cfg, health: RemoteHealth, now: float, ping=ping_remote,
                   healthy_ttl: float = 30.0, unhealthy_ttl: float = 5.0) -> RemoteHealth:
    """Re-ping the remote when its TTL has elapsed (shorter while unhealthy so
    recovery is detected quickly). Mutates and returns `health`."""
    ttl = healthy_ttl if health.healthy else unhealthy_ttl
    if now - health.last_checked >= ttl:
        health.healthy, health.last_error = ping(cfg)
        health.last_checked = now
    return health


def exclude_for(cfg, health: RemoteHealth) -> set:
    """Job types to exclude from claiming: DETECT_FACES when a remote is
    configured but unhealthy; nothing otherwise (local mode always runs)."""
    if cfg.mode == "remote" and not health.healthy:
        return {JobType.DETECT_FACES}
    return set()
