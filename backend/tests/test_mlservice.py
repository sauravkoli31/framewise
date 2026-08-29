import base64

import cv2
import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import framewise.faces.pipeline as P
from framewise.contracts.embeddings import embedding_array
from framewise.mlservice import create_app
from framewise.mlservice.app import require_token

TOKEN = "test-token"


def _client(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", TOKEN)
    return TestClient(create_app(), raise_server_exceptions=False)


def test_healthz_open(monkeypatch):
    c = _client(monkeypatch)
    r = c.get("/healthz")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_hardware_requires_token(monkeypatch):
    c = _client(monkeypatch)
    assert c.get("/v1/hardware").status_code == 401
    r = c.get("/v1/hardware", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200 and "active" in r.json()


def test_hardware_rejects_wrong_token(monkeypatch):
    # Wrong value (not just missing) — exercises the hmac.compare_digest path.
    c = _client(monkeypatch)
    r = c.get("/v1/hardware", headers={"Authorization": f"Bearer {TOKEN}-wrong"})
    assert r.status_code == 401


def test_require_token_dependency(monkeypatch):
    # Direct unit test of the dependency: valid token passes (returns None),
    # invalid/missing token raises 401. Uses compare_digest under the hood but
    # the observable behavior is unchanged.
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", TOKEN)
    assert require_token(f"Bearer {TOKEN}") is None

    with pytest.raises(HTTPException) as exc:
        require_token(f"Bearer {TOKEN}-wrong")
    assert exc.value.status_code == 401

    with pytest.raises(HTTPException) as exc:
        require_token("")
    assert exc.value.status_code == 401

    # No token configured — auth is disabled (short-circuits before compare).
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", "")
    with pytest.raises(HTTPException) as exc:
        require_token(f"Bearer {TOKEN}")
    assert exc.value.status_code == 401


def test_require_token_does_not_require_database_settings(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", TOKEN)
    monkeypatch.delenv("FRAMEWISE_DATABASE_URL", raising=False)

    assert require_token(f"Bearer {TOKEN}") is None


def test_process_frames_uses_service_model_root_without_database(
    monkeypatch, tmp_path,
):
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", TOKEN)
    monkeypatch.setenv("FRAMEWISE_MODEL_ROOT", str(tmp_path))
    monkeypatch.delenv("FRAMEWISE_DATABASE_URL", raising=False)
    captured = {}

    class FakeModel:
        def detect(self, image):
            return []

        def embed_batch(self, crops):
            return np.zeros((0, 512), dtype=np.float32)

    def fake_get_model(model_root=None):
        captured["model_root"] = model_root
        if model_root is None:
            raise AssertionError("ML service must supply its model root")
        return FakeModel()

    monkeypatch.setattr(P, "get_model", fake_get_model)
    ok, encoded = cv2.imencode(
        ".jpg", np.zeros((16, 16, 3), dtype=np.uint8)
    )
    assert ok

    client = TestClient(create_app(), raise_server_exceptions=False)
    response = client.post(
        "/v1/process-frames",
        files=[("frames", ("frame.jpg", encoded.tobytes(), "image/jpeg"))],
        headers={"Authorization": f"Bearer {TOKEN}"},
    )

    assert response.status_code == 200
    assert response.json() == [{"frame_index": 0, "faces": []}]
    assert captured["model_root"] == tmp_path


def test_process_frames_shape_and_auth(monkeypatch):
    # Monkeypatch the pipeline so no model loads; verify request handling + JSON shape.
    from framewise.contracts.enums import QualityFlag
    from framewise.faces.pipeline import FaceResult

    def fake_process_frames(images, model=None):
        out = []
        for i, _ in enumerate(images):
            out.append([FaceResult(
                bbox=np.array([1, 2, 3, 4], np.float32),
                det_score=0.9,
                landmarks=np.zeros((5, 2), np.float32),
                aligned=np.zeros((112, 112, 3), np.uint8),
                embedding=(np.arange(512, dtype=np.float32) / 100.0),
                flags=QualityFlag(0),
            )] if i == 0 else [])  # face only in the first frame
        return out

    monkeypatch.setattr(P, "get_model", lambda model_root: object())
    monkeypatch.setattr(P, "process_frames", fake_process_frames)
    c = _client(monkeypatch)
    files = [("frames", (f"{i}.jpg", b"\xff\xd8fakejpeg", "image/jpeg")) for i in range(2)]

    assert c.post("/v1/process-frames", files=files).status_code == 401  # no token

    r = c.post("/v1/process-frames", files=files,
               headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 2
    assert data[0]["frame_index"] == 0 and len(data[0]["faces"]) == 1
    assert data[1]["faces"] == []
    face = data[0]["faces"][0]
    assert face["bbox"] == [1.0, 2.0, 3.0, 4.0]
    emb = embedding_array(face["embedding"])
    assert emb.shape == (512,) and np.allclose(emb, np.arange(512) / 100.0, atol=1e-6)
    assert base64.b64decode(face["aligned_crop"])  # non-empty JPEG bytes
