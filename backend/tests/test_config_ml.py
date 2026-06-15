from framewise.config import Settings


def test_ml_remote_env_fields(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_URI", "http://gpu.local:8001")
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", "secret123")
    s = Settings()
    assert s.ml_remote_uri == "http://gpu.local:8001"
    assert s.ml_remote_token == "secret123"


def test_ml_remote_defaults_empty():
    s = Settings(_env_file=None)
    assert s.ml_remote_uri == ""
    assert s.ml_remote_token == ""
