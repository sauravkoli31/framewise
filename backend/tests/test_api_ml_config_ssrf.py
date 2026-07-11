"""SSRF hardening for the ml-config endpoints (issue #14).

A caller-supplied remote_uri that points at (or resolves to) a private/
loopback/link-local/metadata address must be rejected with 400 BEFORE any
outbound fetch, so the stored bearer token can never be aimed at an internal
service. A public host passes validation and its preflight response is returned
sanitized, never reflected verbatim."""
import pytest
from fastapi.testclient import TestClient

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    Base.metadata.create_all(get_engine())
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False)


def _explode_httpx(monkeypatch):
    """Make any httpx.Client construction fail the test — proves no outbound
    request was attempted for a blocked target."""
    import httpx

    def _boom(*a, **k):  # pragma: no cover - only hit on a regression
        raise AssertionError("SSRF guard let an outbound httpx request through")

    monkeypatch.setattr(httpx, "Client", _boom)


BLOCKED_LITERALS = [
    "http://169.254.169.254/latest/meta-data/",  # cloud metadata
    "http://127.0.0.1:8001",                      # loopback
    "http://10.0.0.5:8001",                       # private A
    "http://192.168.1.1:8001",                    # private C
    "http://172.16.0.9:8001",                     # private B
    "http://0.0.0.0:8001",                        # unspecified
    "http://[::1]:8001",                          # IPv6 loopback
]


@pytest.mark.parametrize("uri", BLOCKED_LITERALS)
def test_test_endpoint_blocks_internal_literals(monkeypatch, tmp_path, uri):
    _explode_httpx(monkeypatch)
    c = _client(monkeypatch, tmp_path)
    try:
        r = c.post("/api/ml-config/test", json={"remote_uri": uri,
                   "remote_token": "secret"}, headers={"origin": "http://localhost"})
        assert r.status_code == 400
        body = r.json()
        assert body["ok"] is False and body["error"]["code"] == "bad_remote_uri"
        assert "secret" not in r.text  # token never echoed
    finally:
        get_engine.cache_clear()


@pytest.mark.parametrize("uri", BLOCKED_LITERALS)
def test_put_endpoint_blocks_internal_literals(monkeypatch, tmp_path, uri):
    c = _client(monkeypatch, tmp_path)
    try:
        r = c.put("/api/ml-config", json={"mode": "remote", "remote_uri": uri,
                  "remote_token": "secret"}, headers={"origin": "http://localhost"})
        assert r.status_code == 400
        # The malicious URI must NOT have been stored.
        stored = c.get("/api/ml-config").json()["data"]
        assert stored["remote_uri"] != uri and stored["token_set"] is False
    finally:
        get_engine.cache_clear()


def test_hostname_resolving_to_private_is_blocked(monkeypatch, tmp_path):
    """A DNS name that resolves to an internal IP is rejected (every resolved
    address is checked), and no outbound request is made."""
    import socket as socket_mod

    from framewise.api.routers import ml_config

    def fake_getaddrinfo(host, port, *a, **k):
        return [(socket_mod.AF_INET, socket_mod.SOCK_STREAM, 6, "",
                 ("10.1.2.3", port or 0))]

    monkeypatch.setattr(ml_config.socket, "getaddrinfo", fake_getaddrinfo)
    _explode_httpx(monkeypatch)
    c = _client(monkeypatch, tmp_path)
    try:
        r = c.post("/api/ml-config/test",
                   json={"remote_uri": "http://internal.example.com:8001",
                         "remote_token": "secret"},
                   headers={"origin": "http://localhost"})
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "bad_remote_uri"
    finally:
        get_engine.cache_clear()


def test_non_http_scheme_rejected(monkeypatch, tmp_path):
    _explode_httpx(monkeypatch)
    c = _client(monkeypatch, tmp_path)
    try:
        r = c.post("/api/ml-config/test",
                   json={"remote_uri": "file:///etc/passwd"},
                   headers={"origin": "http://localhost"})
        assert r.status_code == 400
    finally:
        get_engine.cache_clear()


def test_public_host_passes_and_response_is_sanitized(monkeypatch, tmp_path):
    """A public host clears validation; the preflight response is a bounded
    summary, not the raw upstream body."""
    import socket as socket_mod

    from framewise.api.routers import ml_config

    monkeypatch.setattr(ml_config.socket, "getaddrinfo",
                        lambda host, port, *a, **k: [
                            (socket_mod.AF_INET, socket_mod.SOCK_STREAM, 6, "",
                             ("93.184.216.34", port or 0))])

    class _Resp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    class _FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, headers=None):
            if url.endswith("/healthz"):
                return _Resp({"ok": True})
            # Upstream returns a big payload with a secret-looking extra field.
            return _Resp({"active": "CUDAExecutionProvider",
                          "active_label": "NVIDIA GPU (CUDA)",
                          "using_gpu": True,
                          "internal_secret": "SHOULD-NOT-BE-REFLECTED",
                          "huge": "x" * 100000})

    import httpx
    monkeypatch.setattr(httpx, "Client", _FakeClient)
    c = _client(monkeypatch, tmp_path)
    try:
        r = c.post("/api/ml-config/test",
                   json={"remote_uri": "http://gpu.example.com:8001",
                         "remote_token": "secret"},
                   headers={"origin": "http://localhost"})
        assert r.status_code == 200
        data = r.json()["data"]
        assert data["ok"] is True
        assert data["hardware"]["active_label"] == "NVIDIA GPU (CUDA)"
        # Raw body must NOT be reflected.
        assert "SHOULD-NOT-BE-REFLECTED" not in r.text
        assert "internal_secret" not in r.text
        assert len(r.text) < 5000
    finally:
        get_engine.cache_clear()
