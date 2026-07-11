from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


class HostOriginGuard(BaseHTTPMiddleware):
    """Anti-DNS-rebinding (Host allowlist) + anti-CSRF (Origin check) guard.

    This is NOT authentication — it does not identify or authorize a caller; it
    only ensures a browser cannot be tricked into driving this loopback server
    from a foreign page (DNS-rebinding) or a foreign origin (CSRF). The real
    access control, when enabled, is the optional password gate (issue #8,
    ``framewise.api.auth.PasswordGate``). Applies to every route.

    - Host allowlist: a request whose ``Host`` is not a loopback name is
      rejected (400). This is the anti-rebinding check — an attacker's page that
      rebinds a DNS name to 127.0.0.1 still sends the *rebound* Host, which is
      not in the allowlist.
    - Origin check (mutations only): a cross-origin ``Origin`` is rejected (403).
      Modern browsers always send ``Origin`` on mutating cross-origin requests,
      so an ABSENT Origin is only trusted when the ``Host`` is itself an
      allowlisted loopback name (the local UI, curl/worker, TestClient). A
      mutating request that has neither a valid Origin nor an allowlisted Host
      (e.g. an absent/spoofed Host) is rejected — closing the absent-Origin
      bypass."""

    def __init__(self, app, allowed_origins: set[str]):
        super().__init__(app)
        self.allowed_origins = allowed_origins

    async def dispatch(self, request: Request, call_next):
        host = (request.headers.get("host") or "").split(":")[0]
        host_allowed = host in ALLOWED_HOSTS
        # A non-empty, non-allowlisted Host is a rebinding attempt → reject.
        # (An absent Host is normally rejected by the server before this
        # middleware runs; it is handled explicitly in the mutation check below.)
        if host and not host_allowed:
            return JSONResponse(
                {"ok": False, "error": {"code": "bad_host",
                                        "message": "host not allowed"}},
                status_code=400)
        if request.method in MUTATING:
            origin = request.headers.get("origin")
            if origin is not None:
                # Origin present: must be an allowlisted same-origin.
                if origin not in self.allowed_origins:
                    return JSONResponse(
                        {"ok": False, "error": {"code": "bad_origin",
                                                "message": "cross-origin denied"}},
                        status_code=403)
            elif not host_allowed:
                # No Origin AND no allowlisted Host: a non-browser/spoofed caller
                # we cannot vouch for. Trusting absent-Origin only for loopback
                # Hosts preserves the local UI / curl / worker / TestClient path
                # (Host 127.0.0.1|localhost) while closing the bypass.
                return JSONResponse(
                    {"ok": False, "error": {"code": "origin_required",
                                            "message": "origin required"}},
                    status_code=403)
        return await call_next(request)
