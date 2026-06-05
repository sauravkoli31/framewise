"""Generate deterministic synthetic 'identities' as simple distinct face-like
images + a labels.json. No real faces -> no privacy/licensing concerns. Each
identity is a fixed seed; multiple variations per identity (jitter) so a
clustering test has signal. Real detector/embedder golden assets get swapped in
by Plan 2 — this only provides STRUCTURAL fixtures for the foundation.

Regenerate with:  uv pip install pillow numpy  &&  python fixtures/gen_faces.py
(pillow is already in the backend dev extras).
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image

OUT = Path(__file__).parent
IDENTITIES, PER_ID = 4, 6


def render(seed: int, jitter: int) -> Image.Image:
    rng = np.random.RandomState(seed)
    base = rng.randint(40, 200, size=(3,))
    img = np.tile(base, (112, 112, 1)).astype(np.uint8)
    jr = np.random.RandomState(seed * 100 + jitter)
    img = np.clip(img + jr.randint(-12, 12, size=img.shape), 0, 255).astype(np.uint8)
    # a distinguishing block per identity
    img[30:70, 30:70] = (base * 0.5).astype(np.uint8)
    return Image.fromarray(img)


def main() -> None:
    (OUT / "clips").mkdir(exist_ok=True)
    labels = []
    for pid in range(IDENTITIES):
        for j in range(PER_ID):
            name = f"id{pid}_v{j}.png"
            render(pid + 1, j).save(OUT / "clips" / name)
            labels.append({"file": f"clips/{name}", "identity": f"person_{pid}"})
    (OUT / "labels.json").write_text(json.dumps(labels, indent=2))
    print(f"wrote {len(labels)} fixture images")


if __name__ == "__main__":
    main()
