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
