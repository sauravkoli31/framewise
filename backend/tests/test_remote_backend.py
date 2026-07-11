import base64

import cv2
import httpx
import numpy as np
import pytest

from framewise.contracts.embeddings import pack_embedding
from framewise.faces.inference import RemoteBackend, RemoteUnavailable


def _canned_response(request):
    # One frame, one face — echo a known embedding/crop.
    emb = (np.arange(512, dtype=np.float32) / 100.0)
    ok, buf = cv2.imencode(".jpg", np.zeros((112, 112, 3), np.uint8))
    face = {"bbox": [1, 2, 3, 4], "det_score": 0.9,
            "landmarks": [[0, 0]] * 5, "flags": 0,
            "embedding": base64.b64encode(pack_embedding(emb)).decode(),
            "aligned_crop": base64.b64encode(buf.tobytes()).decode()}
    return httpx.Response(200, json=[{"frame_index": 0, "faces": [face]}])


def _backend(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler),
                          base_url="http://ml.test")
    return RemoteBackend("http://ml.test", "tok", client=client)


def test_maps_response_to_faceresults():
    rb = _backend(_canned_response)
    out = rb.process_frames([np.zeros((10, 10, 3), np.uint8)])
    assert len(out) == 1 and len(out[0]) == 1
    f = out[0][0]
    assert f.embedding.shape == (512,)
    assert abs(float(np.dot(f.embedding, f.embedding)) - float(np.sum((np.arange(512)/100.0)**2))) < 1e-3
    assert f.aligned.shape == (112, 112, 3)
    assert list(f.bbox) == [1.0, 2.0, 3.0, 4.0]


def test_empty_images_returns_empty():
    rb = _backend(_canned_response)
    assert rb.process_frames([]) == []


def test_connect_error_is_remote_unavailable():
    def boom(request):
        raise httpx.ConnectError("refused", request=request)
    with pytest.raises(RemoteUnavailable):
        _backend(boom).process_frames([np.zeros((10, 10, 3), np.uint8)])


def test_5xx_is_remote_unavailable():
    def err(request):
        return httpx.Response(503, text="down")
    with pytest.raises(RemoteUnavailable):
        _backend(err).process_frames([np.zeros((10, 10, 3), np.uint8)])


def test_4xx_propagates_as_real_error():
    def bad(request):
        return httpx.Response(400, text="bad request")
    with pytest.raises(httpx.HTTPStatusError):
        _backend(bad).process_frames([np.zeros((10, 10, 3), np.uint8)])


class _FakeClient:
    """Stand-in for httpx.Client that records construction/close and answers
    process-frames requests with an empty-faces response."""
    instances: list = []

    def __init__(self, *a, **kw):
        self.closed = False
        _FakeClient.instances.append(self)

    def post(self, *a, **kw):
        req = httpx.Request("POST", "http://ml.test/v1/process-frames")
        return httpx.Response(200, json=[{"frame_index": 0, "faces": []}], request=req)

    def close(self):
        self.closed = True


def test_owned_client_is_built_once_and_reused_across_calls(monkeypatch):
    """No client injected: RemoteBackend must lazily create ONE httpx.Client and
    reuse it for every process_frames call, not open a fresh connection per call."""
    _FakeClient.instances = []
    monkeypatch.setattr(httpx, "Client", _FakeClient)

    rb = RemoteBackend("http://ml.test", "tok")
    rb.process_frames([np.zeros((10, 10, 3), np.uint8)])
    rb.process_frames([np.zeros((10, 10, 3), np.uint8)])
    rb.process_frames([np.zeros((10, 10, 3), np.uint8)])

    assert len(_FakeClient.instances) == 1, "client constructed more than once"
    assert _FakeClient.instances[0].closed is False, "client closed between calls"

    rb.close()
    assert _FakeClient.instances[0].closed is True, "close() did not close the owned client"


def test_context_manager_closes_the_owned_client(monkeypatch):
    _FakeClient.instances = []
    monkeypatch.setattr(httpx, "Client", _FakeClient)

    with RemoteBackend("http://ml.test", "tok") as rb:
        rb.process_frames([np.zeros((10, 10, 3), np.uint8)])
    assert _FakeClient.instances[0].closed is True


def test_injected_client_is_never_closed_by_the_backend():
    client = _FakeClient()
    rb = RemoteBackend("http://ml.test", "tok", client=client)
    rb.process_frames([np.zeros((10, 10, 3), np.uint8)])
    rb.process_frames([np.zeros((10, 10, 3), np.uint8)])
    rb.close()
    assert client.closed is False, "backend closed a client it did not own"
