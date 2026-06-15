import cv2
import numpy as np
from fastapi.testclient import TestClient

from framewise.faces.inference import LocalBackend, RemoteBackend
from framewise.mlservice import create_app

TOKEN = "parity-token"


def test_local_remote_parity(face_image, monkeypatch):
    """RemoteBackend (real request + mapping code) against the in-process ML
    service must be functionally equivalent to LocalBackend. Frames travel as
    JPEG (the production wire format), so the remote re-detects on slightly
    compressed pixels — embeddings are functionally identical (cosine > 0.99),
    not bit-identical."""
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", TOKEN)
    img = cv2.imread(str(face_image("personA_1.jpg")))
    frames = [img, np.zeros_like(img)]   # one with a face, one blank

    local = LocalBackend().process_frames(frames)

    # TestClient is a sync httpx.Client that drives the ASGI app in-process,
    # so the REAL RemoteBackend code path is exercised end to end.
    client = TestClient(create_app())
    remote = RemoteBackend("http://testserver", TOKEN, client=client).process_frames(frames)

    assert [len(f) for f in local] == [len(f) for f in remote]
    assert len(local[0]) >= 1 and remote[1] == []
    lf, rf = local[0][0], remote[0][0]
    assert float(np.dot(lf.embedding, rf.embedding)) > 0.99   # functional identity
    assert rf.embedding.shape == (512,)
    assert rf.aligned.shape == (112, 112, 3)
    assert abs(lf.det_score - rf.det_score) < 0.05
