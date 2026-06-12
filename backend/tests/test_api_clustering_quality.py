from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base
from framewise.faces.diagnostics import quality_verdict


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False)


def _report(p50, overlap, pairs=5):
    return {"cross_video_pairs": pairs, "genuine_cross_video": {"p50": p50},
            "operating_points": {"distributions_overlap": overlap}}


def test_quality_verdict_levels():
    assert quality_verdict({"cross_video_pairs": 0})["level"] == "unknown"
    assert quality_verdict(_report(0.47, True))["level"] == "poor"    # overlap
    assert quality_verdict(_report(0.40, False))["level"] == "poor"   # low genuine
    assert quality_verdict(_report(0.50, False))["level"] == "fair"
    assert quality_verdict(_report(0.70, False))["level"] == "good"


def test_clustering_quality_endpoint(monkeypatch, tmp_path):
    r = _client(monkeypatch, tmp_path).get("/api/clustering/quality")
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["verdict"]["level"] in ("unknown", "poor", "fair", "good")
    assert "noise_faces" in d and "persons_total" in d
    # empty DB -> no cross-video pairs -> unknown
    assert d["verdict"]["level"] == "unknown"
