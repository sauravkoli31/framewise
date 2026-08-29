"""Stateless remote ML service: wraps the local face pipeline behind HTTP so a
GPU box can serve inference for a low-spec orchestrator. No DB, no media, no
DATA_DIR — only model weights. Bearer-guarded /v1/*; open /healthz."""
import hmac

import cv2
import numpy as np
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile

import framewise.faces.pipeline as pipeline
from framewise.contracts.mlwire import frame_to_wire_dict
from framewise.mlservice.config import load_ml_service_settings

_MODEL_READY = False


def require_token(authorization: str = Header(default="")) -> None:
    token = load_ml_service_settings().token
    if not token or not hmac.compare_digest(authorization, f"Bearer {token}"):
        raise HTTPException(status_code=401, detail="missing or invalid token")


def _aligned_jpeg(r) -> bytes:
    """JPEG-encode a FaceResult's aligned crop, or ``b""`` if encoding fails
    (base64 of ``b""`` is ``""`` — the legacy failed-imencode encoding)."""
    ok, buf = cv2.imencode(".jpg", r.aligned)
    return buf.tobytes() if ok else b""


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
        # Decompression-bomb guard (defense in depth): cap each frame's raw byte
        # length BEFORE decode, then its DECODED dimensions, before it ever reaches
        # the model. Shares the caps with the upload API (faces.reference) so the
        # limits stay in one place; the byte-before-decode ordering mirrors the API.
        from framewise.faces.reference import (MAX_REFERENCE_BYTES,
                                               MAX_REFERENCE_PIXELS,
                                               MAX_REFERENCE_SIDE,
                                               probe_image_dims)
        images = []
        for f in frames:
            data = await f.read()
            # Byte cap first (cheapest, before any decode allocation).
            if len(data) > MAX_REFERENCE_BYTES:
                raise HTTPException(status_code=413,
                                    detail="frame exceeds the byte-size limit")
            # Pre-decode bomb guard: reject an over-cap DECLARED size read from
            # the image header before cv2.imdecode allocates h*w*3 bytes. A None
            # probe (unparseable header) is left to imdecode below (unchanged).
            dims = probe_image_dims(data)
            if dims is not None:
                dw, dh = dims
                if max(dw, dh) > MAX_REFERENCE_SIDE or dw * dh > MAX_REFERENCE_PIXELS:
                    raise HTTPException(status_code=413,
                                        detail="frame exceeds dimension limits")
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            # Only enforce the caps on a successfully-decoded frame; a None decode
            # is left to the pipeline (unchanged behavior).
            if img is not None:
                h, w = int(img.shape[0]), int(img.shape[1])
                if max(h, w) > MAX_REFERENCE_SIDE or h * w > MAX_REFERENCE_PIXELS:
                    raise HTTPException(status_code=413,
                                        detail="frame exceeds dimension limits")
            images.append(img)
        settings = load_ml_service_settings()
        model = pipeline.get_model(settings.model_root)
        results = pipeline.process_frames(images, model=model)
        _MODEL_READY = True
        # Encode the response through the shared wire contract so the client
        # (RemoteBackend) and server can never drift. JPEG-encoding stays here
        # (cv2 is a server dep); the contract does the base64 + embedding pack.
        return [frame_to_wire_dict(i, [(r, _aligned_jpeg(r)) for r in faces])
                for i, faces in enumerate(results)]

    return app
