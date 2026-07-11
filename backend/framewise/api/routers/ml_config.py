"""Read/write the ML processing config (app_config rows) and preflight a remote.
The token is stored as-is (a shared secret, single-user local-first) but NEVER
echoed back — responses only report whether one is set.

SSRF hardening (issue #14): a caller-supplied ``remote_uri`` is validated BEFORE
any outbound fetch and before it is stored (the worker later sends the bearer
token there). Hosts resolving to private/loopback/link-local (incl. the
169.254.169.254 cloud-metadata IP)/multicast/reserved/unspecified addresses are
rejected, so the stored token can never be aimed at an internal service. The
preflight also returns only a sanitized summary — never the raw upstream body or
raw error text — so an upstream response can't be reflected back to the caller."""
import ipaddress
import socket
from urllib.parse import urlparse

from fastapi import APIRouter, Body
from starlette.responses import JSONResponse

from framewise.api.deps import get_engine
from framewise.contracts.envelope import error, ok
from framewise.db.models import AppConfig
from framewise.db.session import make_session_factory
from framewise.faces.backends import resolve_ml_config

router = APIRouter()

_KEYS = {
    "mode": "ml.mode",
    "remote_uri": "ml.remote_uri",
    "remote_token": "ml.remote_token",
    "timeout_seconds": "ml.timeout_seconds",
    "batch_size": "ml.batch_size",
}


def _ip_blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True if ``ip`` is a non-routable / internal / metadata target we refuse
    to fetch. Covers 127.0.0.0/8 & ::1 (loopback), 10/8 172.16/12 192.168/16 &
    fc00::/7 (private), 169.254.0.0/16 incl. 169.254.169.254 & fe80::/10
    (link-local, cloud metadata), 224/4 & ff00::/8 (multicast), reserved, and
    0.0.0.0 / :: (unspecified)."""
    if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified):
        return True
    # An IPv4-mapped IPv6 address (::ffff:10.0.0.5) must be judged on its v4 form.
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        return _ip_blocked(mapped)
    return False


def _validate_remote_uri(uri: str) -> str | None:
    """Return an error message if ``uri`` is unsafe to fetch, else ``None``.

    Requires an http(s) scheme and a host. A literal-IP host is checked
    directly; a hostname is resolved with ``getaddrinfo`` and EVERY resolved
    address must be public — a name that maps to any internal address is
    rejected. A host that does not resolve at all is allowed (there is no
    address to send the token to; the fetch will simply fail), which also keeps
    offline/placeholder config values usable."""
    parsed = urlparse(uri)
    if parsed.scheme not in ("http", "https"):
        return "remote_uri must be an http:// or https:// URL"
    try:
        host = parsed.hostname
    except ValueError:
        return "remote_uri has an invalid host"
    if not host:
        return "remote_uri must include a host"
    # Literal IP host — check without any DNS lookup.
    try:
        return None if not _ip_blocked(ipaddress.ip_address(host)) else \
            "remote_uri host is not an allowed address"
    except ValueError:
        pass  # not a literal IP → resolve the hostname below
    try:
        infos = socket.getaddrinfo(host, parsed.port or None,
                                   proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError):
        return None  # unresolvable → not an internal target; let the fetch fail
    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            return "remote_uri host is not an allowed address"
        if _ip_blocked(ip):
            return "remote_uri host is not an allowed address"
    return None


def _reject(message: str) -> JSONResponse:
    return JSONResponse(status_code=400,
                        content=error("bad_remote_uri", message))


def _public(cfg) -> dict:
    return {
        "mode": cfg.mode,
        "remote_uri": cfg.remote_uri,
        "token_set": bool(cfg.remote_token),
        "timeout_seconds": cfg.timeout_seconds,
        "batch_size": cfg.batch_size,
    }


def _sanitize_hardware(payload) -> dict | None:
    """Reflect only a bounded, known-key summary of the upstream hardware JSON —
    never the raw body — so an SSRF/compromised upstream can't smuggle arbitrary
    data back through this endpoint. Keeps the one field the UI shows."""
    if not isinstance(payload, dict):
        return None
    out: dict = {}
    for key in ("active", "active_label"):
        value = payload.get(key)
        if isinstance(value, str):
            out[key] = value[:200]
    using_gpu = payload.get("using_gpu")
    if isinstance(using_gpu, bool):
        out["using_gpu"] = using_gpu
    return out or None


@router.get("/ml-config")
def get_ml_config():
    with make_session_factory(get_engine())() as s:
        return ok(_public(resolve_ml_config(s)))


@router.put("/ml-config", responses={400: {"description": "Malformed request body"}})
def put_ml_config(
    mode: str = Body(...),
    remote_uri: str = Body(""),
    remote_token: str | None = Body(None),
    timeout_seconds: float = Body(60),
    batch_size: int = Body(16),
):
    if mode not in ("local", "remote"):
        return error("bad_mode", "mode must be local or remote")
    # Validate BEFORE storing: the worker will later send the bearer token to
    # whatever URI we persist, so an internal target must never be stored.
    if remote_uri:
        reason = _validate_remote_uri(remote_uri)
        if reason:
            return _reject(reason)
    updates = {
        "ml.mode": mode,
        "ml.remote_uri": remote_uri,
        "ml.timeout_seconds": str(timeout_seconds),
        "ml.batch_size": str(batch_size),
    }
    # Only overwrite the token when a new one is supplied (None = leave as-is).
    if remote_token is not None:
        updates["ml.remote_token"] = remote_token
    with make_session_factory(get_engine())() as s:
        for key, value in updates.items():
            row = s.get(AppConfig, key)
            if row is None:
                s.add(AppConfig(key=key, value=value))
            else:
                row.value = value
        s.commit()
        return ok(_public(resolve_ml_config(s)))


@router.post("/ml-config/test", responses={400: {"description": "Malformed request body"}})
def test_ml_config(
    remote_uri: str = Body(...),
    remote_token: str | None = Body(None),
    timeout_seconds: float = Body(10),
):
    # Validate BEFORE any fetch so the stored bearer token is never sent to a
    # caller-supplied internal/metadata target.
    reason = _validate_remote_uri(remote_uri)
    if reason:
        return _reject(reason)
    import httpx
    with make_session_factory(get_engine())() as s:
        cfg = resolve_ml_config(s)
    token = remote_token if remote_token is not None else cfg.remote_token
    base = remote_uri.rstrip("/")
    headers = {"Authorization": f"Bearer {token}"}
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            h = client.get(f"{base}/healthz")
            h.raise_for_status()
            hw = client.get(f"{base}/v1/hardware", headers=headers)
            hw.raise_for_status()
    except httpx.HTTPStatusError as e:
        # Report only the status code — never the upstream response body.
        return ok({"ok": False, "hardware": None,
                   "error": f"upstream returned HTTP {e.response.status_code}"})
    except httpx.TimeoutException:
        return ok({"ok": False, "hardware": None, "error": "connection timed out"})
    except httpx.HTTPError:
        # Connection/DNS/protocol failure. Use a fixed category — the exception
        # text can echo upstream/response data.
        return ok({"ok": False, "hardware": None, "error": "could not reach remote"})
    try:
        payload = hw.json()
    except ValueError:
        payload = None
    return ok({"ok": True, "hardware": _sanitize_hardware(payload), "error": None})
