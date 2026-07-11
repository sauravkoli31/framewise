"""Inference seam: the face pipeline talks to an `InferenceBackend` so GPU work
can run locally (today) or, later, on a remote ML service. Phase A ships only
`LocalBackend`; `RemoteBackend` arrives in a later phase.

`LocalBackend` imports the pipeline (and therefore insightface/onnxruntime)
lazily inside `process_frames`, so a remote-only deploy that never calls the
local backend stays light."""
from typing import Protocol, runtime_checkable

import numpy as np

from framewise.faces.pipeline import FaceResult


@runtime_checkable
class InferenceBackend(Protocol):
    """Detect + embed faces for a batch of frames. Returns one list of
    FaceResult per input image, in input order."""

    def process_frames(self, images: list[np.ndarray]) -> list[list[FaceResult]]:
        ...


class LocalBackend:
    """Runs the local face pipeline in-process (today's behavior)."""

    def process_frames(self, images: list[np.ndarray]) -> list[list[FaceResult]]:
        from framewise.faces.pipeline import process_frames
        return process_frames(images)


class RemoteUnavailable(Exception):
    """Infra failure talking to the remote ML service (connect/timeout/5xx).
    Distinct from a genuine bad-response error so the worker can pause the queue
    instead of burning the job's retry budget."""


class RemoteBackend:
    """Talks to a remote `framewise.mlservice` over HTTP. JPEG-encodes frames,
    POSTs them as one multipart request, maps the response back to FaceResults.
    Raises RemoteUnavailable on infra failures; lets genuine 4xx errors propagate."""

    def __init__(self, base_url: str, token: str, timeout: float = 60.0,
                 client=None) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._client = client       # injected (tests / reuse); we never close this one
        self._owned_client = None   # lazily built on first use; reused across calls,
                                     # closed by close()/context-exit

    def __enter__(self) -> "RemoteBackend":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        """Close the lazily-created client, if one was ever built. No-op when a
        client was injected — the injector owns that one's lifecycle."""
        if self._owned_client is not None:
            self._owned_client.close()
            self._owned_client = None

    def process_frames(self, images: list[np.ndarray]) -> list[list[FaceResult]]:
        import cv2
        import httpx

        from framewise.contracts.mlwire import (WireFrame, decode_aligned_jpeg,
                                                wire_to_face)

        if not images:
            return []
        files = []
        for i, img in enumerate(images):
            ok, buf = cv2.imencode(".jpg", img)
            files.append(("frames", (f"{i}.jpg", buf.tobytes(), "image/jpeg")))
        headers = {"Authorization": f"Bearer {self.token}"}
        client = self._client
        if client is None:
            # Lazily build ONE client and reuse it for the backend's lifetime
            # (keep-alive across chunks) instead of opening a fresh connection
            # per process_frames call.
            if self._owned_client is None:
                self._owned_client = httpx.Client(base_url=self.base_url, timeout=self.timeout)
            client = self._owned_client
        try:
            resp = client.post("/v1/process-frames", files=files, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code >= 500:
                raise RemoteUnavailable(f"remote {e.response.status_code}") from e
            raise
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout,
                httpx.TimeoutException, httpx.TransportError) as e:
            raise RemoteUnavailable(str(e)) from e

        out: list[list[FaceResult]] = []
        for frame_json in data:
            frame = WireFrame.model_validate(frame_json)
            faces = []
            for wf in frame.faces:
                # JPEG decode needs cv2 (kept here, not in the contract layer);
                # the contract does the base64 + embedding unpack.
                crop = cv2.imdecode(
                    np.frombuffer(decode_aligned_jpeg(wf), np.uint8),
                    cv2.IMREAD_COLOR)
                faces.append(wire_to_face(wf, crop))
            out.append(faces)
        return out
