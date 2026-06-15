"""Stateless remote ML service: wraps the local face pipeline behind HTTP so a
GPU box can serve inference for a low-spec orchestrator. No DB, no media, no
DATA_DIR — only model weights. Bearer-guarded /v1/*; open /healthz."""
import base64

import cv2
import numpy as np
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile

from framewise.config import get_settings
from framewise.contracts.embeddings import pack_embedding

_MODEL_READY = False


def require_token(authorization: str = Header(default="")) -> None:
    token = get_settings().ml_remote_token
    if not token or authorization != f"Bearer {token}":
        raise HTTPException(status_code=401, detail="missing or invalid token")


def _face_json(r) -> dict:
    ok, buf = cv2.imencode(".jpg", r.aligned)
    crop_b64 = base64.b64encode(buf.tobytes()).decode() if ok else ""
    return {
        "bbox": [float(x) for x in r.bbox],
        "det_score": float(r.det_score),
        "landmarks": [[float(x) for x in pt] for pt in r.landmarks],
        "flags": int(r.flags),
        "embedding": base64.b64encode(pack_embedding(r.embedding)).decode(),
        "aligned_crop": crop_b64,
    }


def create_app() -> FastAPI:
    app = FastAPI(title="Framewise ML Service", version="0.0.0")

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True, "model_loaded": _MODEL_READY}

    @app.get("/v1/hardware", dependencies=[Depends(require_token)])
    def hardware() -> dict:
        from framewise.faces.model import provider_info
        return provider_info()

    @app.post("/v1/process-frames", dependencies=[Depends(require_token)])
    async def process_frames_ep(frames: list[UploadFile] = File(...)) -> list:
        global _MODEL_READY
        from framewise.faces.pipeline import process_frames
        images = []
        for f in frames:
            data = await f.read()
            images.append(cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR))
        results = process_frames(images)
        _MODEL_READY = True
        return [{"frame_index": i, "faces": [_face_json(r) for r in faces]}
                for i, faces in enumerate(results)]

    return app
