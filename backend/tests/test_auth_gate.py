"""Optional password gate (issue #8).

Default-OFF is the load-bearing invariant: with FRAMEWISE_PASSWORD_HASH unset
(the whole suite's default) the API is open, exactly as before. When the hash is
set, HTTP Basic auth is required on every route except the liveness endpoints.

Test passwords are generated at runtime (never literals in the source) so a
static secret scanner has nothing to flag."""
import base64
import secrets

from fastapi.testclient import TestClient

from framewise.api.app import create_app
from framewise.api.auth import _basic_password, hash_password, verify_password
from framewise.api.deps import get_engine
from framewise.db.models import Base

# Generated per test run — no password literal appears in this file.
_PW = secrets.token_urlsafe(12)
_WRONG_PW = secrets.token_urlsafe(12)
_HASH = hash_password(_PW)


def _client(monkeypatch, tmp_path, *, password_hash=None):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    if password_hash is not None:
        monkeypatch.setenv("FRAMEWISE_PASSWORD_HASH", password_hash)
    get_engine.cache_clear()
    Base.metadata.create_all(get_engine())
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False)


# ── the hashing util ─────────────────────────────────────────────────────────

def test_hash_verify_roundtrip_and_rejects_wrong():
    pw = secrets.token_urlsafe(12)
    stored = hash_password(pw)
    assert stored.startswith("pbkdf2_sha256$")
    assert verify_password(pw, stored) is True
    assert verify_password(secrets.token_urlsafe(12), stored) is False
    assert verify_password("", stored) is False


def test_hash_is_salted_unique():
    assert hash_password(_PW) != hash_password(_PW)


def test_verify_rejects_malformed_stored_hash():
    for bad in ("", "nope", "pbkdf2_sha256$notanint$aa$bb", "other$1$aa$bb"):
        assert verify_password("x", bad) is False


def test_basic_password_parsing_ignores_username():
    header = "Basic " + base64.b64encode(f"anyuser:{_PW}".encode()).decode()
    assert _basic_password(header) == _PW
    assert _basic_password("Bearer abc") is None
    assert _basic_password("Basic !!!not-b64") is None


# ── the gate, default-OFF ────────────────────────────────────────────────────

def test_no_hash_means_no_auth(monkeypatch, tmp_path):
    """The default the whole suite relies on: unset hash → open API, no 401."""
    c = _client(monkeypatch, tmp_path)
    try:
        assert c.get("/api/ml-config").status_code == 200
    finally:
        get_engine.cache_clear()


def test_no_hash_adds_no_middleware(monkeypatch, tmp_path):
    """Proof the default path is byte-for-byte unchanged: the PasswordGate is
    not even present in the middleware stack when no hash is configured."""
    from framewise.api.auth import PasswordGate
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    get_engine.cache_clear()
    try:
        app = create_app(serve_spa=False)
        classes = {m.cls for m in app.user_middleware}
        assert PasswordGate not in classes
    finally:
        get_engine.cache_clear()


# ── the gate, ON ─────────────────────────────────────────────────────────────

def test_missing_credentials_challenge(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path, password_hash=_HASH)
    try:
        r = c.get("/api/ml-config")
        assert r.status_code == 401
        assert r.headers["WWW-Authenticate"] == 'Basic realm="Framewise"'
        assert r.json()["error"]["code"] == "unauthorized"
    finally:
        get_engine.cache_clear()


def test_wrong_password_rejected(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path, password_hash=_HASH)
    try:
        r = c.get("/api/ml-config", auth=("framewise", _WRONG_PW))
        assert r.status_code == 401
    finally:
        get_engine.cache_clear()


def test_correct_password_allowed_any_username(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path, password_hash=_HASH)
    try:
        # Username is ignored — only the password matters.
        r = c.get("/api/ml-config", auth=("whoever", _PW))
        assert r.status_code == 200
        r2 = c.get("/api/ml-config", auth=("", _PW))
        assert r2.status_code == 200
    finally:
        get_engine.cache_clear()


def test_mutation_gated_then_allowed(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path, password_hash=_HASH)
    try:
        body = {"echo": "x"}
        headers = {"origin": "http://localhost"}
        assert c.post("/api/jobs/noop", json=body, headers=headers).status_code == 401
        r = c.post("/api/jobs/noop", json=body, headers=headers,
                   auth=("framewise", _PW))
        assert r.status_code == 200
    finally:
        get_engine.cache_clear()


def test_health_open_even_when_gated(monkeypatch, tmp_path):
    c = _client(monkeypatch, tmp_path, password_hash=_HASH)
    try:
        r = c.get("/api/health")  # no credentials
        assert r.status_code == 200 and r.json()["ok"] is True
    finally:
        get_engine.cache_clear()
