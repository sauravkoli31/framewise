from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False)


def test_hardware_endpoint_reports_accelerator_and_metrics(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path)
    r = client.get("/api/system/hardware")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    data = body["data"]

    acc = data["accelerator"]
    # an active provider is always reported, with a human label and a gpu flag
    assert isinstance(acc["active"], str) and acc["active"].endswith("ExecutionProvider")
    assert isinstance(acc["active_label"], str) and acc["active_label"]
    assert isinstance(acc["using_gpu"], bool)
    # CPU is always present as the fallback tail of the selection
    assert "CPUExecutionProvider" in acc["selected_providers"]
    assert any(p["provider"] == "CPUExecutionProvider" for p in acc["available"])
    # every available provider carries a label + accelerator flag
    for p in acc["available"]:
        assert set(p) == {"provider", "label", "accelerator"}

    # metrics degrade gracefully: 'system' always present (possibly empty),
    # 'temperature_available' is a bool, gpu only when readable
    metrics = data["metrics"]
    assert isinstance(metrics["system"], dict)
    assert isinstance(metrics["temperature_available"], bool)
