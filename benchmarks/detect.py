"""Shared detection + alignment held constant across recognition models.

One buffalo_l RetinaFace detector aligns each face to a 112x112 BGR crop via
insightface's norm_crop (the ArcFace 5-point similarity transform). Recognition
models then embed identical crops, so comparisons isolate recognition."""
import time
from pathlib import Path

import numpy as np


def best_face(aligned):
    """Highest-det_score entry of a list of (crop, score, bbox), or None."""
    return max(aligned, key=lambda t: t[1], default=None)


class Detector:
    def __init__(self, device="gpu", det_size=(640, 640)):
        import onnxruntime as ort
        from insightface.app import FaceAnalysis

        from framewise.faces.model import select_providers

        if device == "gpu":
            providers = select_providers(set(ort.get_available_providers()))
        else:
            providers = ["CPUExecutionProvider"]
        ctx_id = -1 if providers[0] == "CPUExecutionProvider" else 0
        self.app = FaceAnalysis(name="buffalo_l", allowed_modules=["detection"],
                                providers=providers)
        self.app.prepare(ctx_id=ctx_id, det_size=det_size)
        self.actual_backend = self.app.models["detection"].session.get_providers()[0]

    def aligned_faces(self, img_bgr):
        """All detected faces as (crop112_bgr, det_score, bbox)."""
        from insightface.utils import face_align

        out = []
        for f in self.app.get(img_bgr):
            crop = face_align.norm_crop(img_bgr, f.kps, image_size=112)
            out.append((crop, float(f.det_score), np.asarray(f.bbox, np.float32)))
        return out

    def best_crop(self, img_bgr):
        """Aligned crop of the highest-scoring face in an image, or None."""
        chosen = best_face(self.aligned_faces(img_bgr))
        return chosen[0] if chosen else None


def crops_from_video(detector, video, max_frames, max_faces):
    """Decode the video (reusing run_pipeline.decode_frames) and return up to
    `max_faces` aligned crops, plus mean per-frame detect ms and face count."""
    from run_pipeline import decode_frames

    frames, _ = decode_frames(Path(video), max_frames)
    crops, per_frame_ms = [], []
    for fr in frames:
        t = time.perf_counter()
        faces = detector.aligned_faces(fr)
        per_frame_ms.append(1000 * (time.perf_counter() - t))
        crops.extend(c for c, _, _ in faces)
        if len(crops) >= max_faces:
            break
    return crops[:max_faces], float(np.mean(per_frame_ms)) if per_frame_ms else 0.0
