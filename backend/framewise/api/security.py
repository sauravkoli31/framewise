from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


class HostOriginGuard(BaseHTTPMiddleware):
    """Block DNS-rebinding (Host allowlist) and cross-origin mutations (Origin
    check), even when no password is set. Applies to every route."""

    def __init__(self, app, allowed_origins: set[str]):
        super().__init__(app)
        self.allowed_origins = allowed_origins

    async def dispatch(self, request: Request, call_next):
        host = (request.headers.get("host") or "").split(":")[0]
        # An absent Host is allowed: HTTP/1.1 requires it, and the server
        # rejects host-less requests before this middleware ever runs.
        if host and host not in ALLOWED_HOSTS:
            return JSONResponse(
                {"ok": False, "error": {"code": "bad_host",
                                        "message": "host not allowed"}},
                status_code=400)
        if request.method in MUTATING:
            origin = request.headers.get("origin")
            # An absent Origin means a non-browser client (curl, scripts, the
            # worker); browsers always send Origin on cross-origin requests, so
            # absent-Origin is safe to allow.
            if origin and origin not in self.allowed_origins:
                return JSONResponse(
                    {"ok": False, "error": {"code": "bad_origin",
                                            "message": "cross-origin denied"}},
                    status_code=403)
        return await call_next(request)
