"""Optional password gate (GitHub issue #8).

Default-OFF: when ``settings.password_hash`` is unset (the default) there is NO
authentication and NO behavior change — the gate middleware is not even mounted
(see ``framewise.api.app.create_app``), so a local loopback install stays open
exactly as before.

When an operator sets ``FRAMEWISE_PASSWORD_HASH`` the whole API is gated behind
HTTP Basic auth: the browser prompts natively and then auto-sends the credential
with every same-origin subresource (``img``/``video``), so NO frontend change is
needed. The username is ignored; only the password is verified.

Hashes are self-describing so the stored value carries its own algorithm/params:

    pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>

Everything here is Python standard library only (``hashlib`` + ``hmac`` +
``secrets``) — no bcrypt/passlib dependency.

Generate a hash to paste into ``FRAMEWISE_PASSWORD_HASH``:

    python -m framewise.api.auth            # prompts twice, no echo
    python -m framewise.api.auth 'my pass'  # non-interactive (arg)
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
from collections import OrderedDict

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

_ALGO = "pbkdf2_sha256"
# OWASP-recommended PBKDF2-HMAC-SHA256 work factor (2023+). The gate caches a
# verified credential (below) so this cost is paid once per unique credential,
# not on every request.
_DEFAULT_ITERATIONS = 600_000
_SALT_BYTES = 16
# Liveness endpoints that must answer without credentials (health checks,
# uptime probes). Kept small and explicit.
DEFAULT_EXEMPT_PATHS = frozenset({"/api/health", "/healthz"})


def hash_password(password: str, *, iterations: int = _DEFAULT_ITERATIONS) -> str:
    """Return a self-describing ``pbkdf2_sha256$iters$salt$hash`` string."""
    salt = _random_salt()
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"{_ALGO}${iterations}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time verify ``password`` against a stored hash.

    Any malformed/empty stored value returns ``False`` instead of raising, so a
    bad ``FRAMEWISE_PASSWORD_HASH`` can never 500 the request path — it just
    denies (fail-closed)."""
    try:
        algo, iters_s, salt_hex, hash_hex = stored.split("$")
        if algo != _ALGO:
            return False
        iterations = int(iters_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except (ValueError, AttributeError):
        return False
    if iterations < 1 or not expected:
        return False
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(derived, expected)


def _random_salt() -> bytes:
    import secrets

    return secrets.token_bytes(_SALT_BYTES)


def _basic_password(header: str) -> str | None:
    """Extract the password from an ``Authorization: Basic <b64>`` header.

    Returns ``None`` for any non-Basic / malformed header. The username is
    ignored entirely (single-user app) — we never branch on it, so there is no
    per-username timing to leak."""
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "basic" or not token:
        return None
    try:
        decoded = base64.b64decode(token, validate=True).decode("utf-8", "replace")
    except (binascii.Error, ValueError):
        return None
    if ":" not in decoded:
        return None
    _username, _, password = decoded.partition(":")
    return password


class PasswordGate(BaseHTTPMiddleware):
    """HTTP Basic auth gate. Mounted ONLY when a password hash is configured, so
    the unset/default path never sees this middleware at all.

    This is authentication (a shared secret), which is a different concern from
    ``HostOriginGuard`` (anti-DNS-rebinding + anti-CSRF). On a missing/invalid
    credential it replies ``401`` with ``WWW-Authenticate: Basic realm`` so the
    browser prompts. Liveness paths in ``exempt_paths`` stay open.

    A bounded cache of already-verified Authorization headers means the
    expensive PBKDF2 is computed once per unique credential; only successful
    verifications are cached, so wrong-password floods never populate it."""

    _CACHE_MAX = 32

    def __init__(self, app, password_hash: str, exempt_paths=DEFAULT_EXEMPT_PATHS):
        super().__init__(app)
        self._password_hash = password_hash
        self._exempt = frozenset(exempt_paths)
        self._verified: "OrderedDict[str, None]" = OrderedDict()

    async def dispatch(self, request: Request, call_next):
        if request.url.path in self._exempt:
            return await call_next(request)
        header = request.headers.get("authorization", "")
        if self._authorized(header):
            return await call_next(request)
        return JSONResponse(
            {"ok": False, "error": {"code": "unauthorized",
                                    "message": "authentication required"}},
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="Framewise"'},
        )

    def _authorized(self, header: str) -> bool:
        if not header:
            return False
        key = hashlib.sha256(header.encode("utf-8", "surrogatepass")).hexdigest()
        if key in self._verified:
            self._verified.move_to_end(key)
            return True
        password = _basic_password(header)
        if password is None:
            return False
        if verify_password(password, self._password_hash):
            self._verified[key] = None
            while len(self._verified) > self._CACHE_MAX:
                self._verified.popitem(last=False)
            return True
        return False


def _main(argv: list[str] | None = None) -> int:
    import getpass
    import sys

    args = sys.argv[1:] if argv is None else argv
    if args:
        password = args[0]
    else:
        password = getpass.getpass("Password: ")
        if getpass.getpass("Confirm: ") != password:
            sys.stderr.write("passwords do not match\n")
            return 1
    if not password:
        sys.stderr.write("empty password\n")
        return 1
    sys.stdout.write(hash_password(password) + "\n")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(_main())
