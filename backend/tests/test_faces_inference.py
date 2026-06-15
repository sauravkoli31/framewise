import framewise.faces.pipeline as P
from framewise.faces.inference import InferenceBackend, LocalBackend


def test_local_backend_delegates_to_pipeline(monkeypatch):
    calls = {}

    def fake_process_frames(images):
        calls["n"] = len(images)
        return [["FACE"] for _ in images]

    monkeypatch.setattr(P, "process_frames", fake_process_frames)
    out = LocalBackend().process_frames([object(), object(), object()])
    assert calls["n"] == 3
    assert out == [["FACE"], ["FACE"], ["FACE"]]


def test_local_backend_is_an_inference_backend():
    assert isinstance(LocalBackend(), InferenceBackend)
