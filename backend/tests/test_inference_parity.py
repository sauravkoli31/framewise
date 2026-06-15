import asyncio
import base64

import cv2
import httpx
import numpy as np

from framewise.contracts.embeddings import pack_embedding, unpack_embedding
from framewise.contracts.enums import QualityFlag
from framewise.faces.inference import LocalBackend, RemoteBackend
from framewise.faces.pipeline import FaceResult
from framewise.mlservice import create_app

TOKEN = "parity-token"


async def _remote_process_frames_async(app, token, frames):
    """Drive the ASGI app directly via AsyncClient+ASGITransport."""
    import cv2 as _cv2
    import numpy as _np

    files = []
    for i, img in enumerate(frames):
        ok, buf = _cv2.imencode(".png", img)
        files.append(("frames", (f"{i}.png", buf.tobytes(), "image/png")))
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://ml.test",
    ) as client:
        resp = await client.post("/v1/process-frames", files=files, headers=headers)
    resp.raise_for_status()
    data = resp.json()
    out: list[list[FaceResult]] = []
    for frame in data:
        faces = []
        for f in frame["faces"]:
            crop = _cv2.imdecode(
                _np.frombuffer(base64.b64decode(f["aligned_crop"]), _np.uint8),
                _cv2.IMREAD_COLOR)
            faces.append(FaceResult(
                bbox=_np.asarray(f["bbox"], _np.float32),
                det_score=float(f["det_score"]),
                landmarks=_np.asarray(f["landmarks"], _np.float32),
                aligned=crop,
                embedding=unpack_embedding(base64.b64decode(f["embedding"])),
                flags=QualityFlag(int(f["flags"])),
            ))
        out.append(faces)
    return out


def test_local_remote_parity(face_image, monkeypatch):
    monkeypatch.setenv("FRAMEWISE_ML_REMOTE_TOKEN", TOKEN)
    img = cv2.imread(str(face_image("personA_1.jpg")))
    frames = [img, np.zeros_like(img)]   # one with a face, one blank

    local = LocalBackend().process_frames(frames)

    app = create_app()
    remote = asyncio.run(_remote_process_frames_async(app, TOKEN, frames))

    assert [len(f) for f in local] == [len(f) for f in remote]
    assert len(local[0]) >= 1 and remote[1] == []
    lf, rf = local[0][0], remote[0][0]
    # embeddings travel as exact float32 bytes -> identical (cosine == 1)
    assert float(np.dot(lf.embedding, rf.embedding)) > 0.9999
    assert np.allclose(lf.bbox, rf.bbox, atol=1e-3)
    assert int(lf.flags) == int(rf.flags)
    assert rf.aligned.shape == (112, 112, 3)
