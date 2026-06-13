"""Assemble a looping, muted, low-res animated WebP from a video's already-
sampled preview-frame JPEGs, using Pillow. Pillow bundles its own libwebp, so
this works regardless of the host ffmpeg build (many omit libwebp). PIL is not
an ML lib, so the API still boots ml-free. No subprocess."""
import io
from pathlib import Path

from PIL import Image

FRAME_HOLD_MS = 1000   # each frame stays on screen this long before changing
WIDTH = 320        # output width; height auto (keeps aspect)
QUALITY = 50       # WebP quality (0..100); 50 balances size/quality
METHOD = 4         # libwebp encode effort (0..6); 4 balances size vs encode time
_FRAME_MS = FRAME_HOLD_MS   # per-frame display duration


def make_preview_webp(frame_jpeg_paths: list[Path]) -> bytes:
    """Encode the ordered JPEG frames into one looping animated WebP and return
    its bytes. Raises ValueError if no frames."""
    if not frame_jpeg_paths:
        raise ValueError("no frames to encode")
    frames: list[Image.Image] = []
    for p in frame_jpeg_paths:
        im = Image.open(p).convert("RGB")
        if im.width != WIDTH:
            height = max(1, round(im.height * WIDTH / im.width))
            im = im.resize((WIDTH, height), Image.Resampling.LANCZOS)
        frames.append(im)
    if len(frames) == 1:
        # libwebp collapses identical frames into a static image, breaking the
        # "always animated" contract.  Append a 1-pixel-different twin so the
        # encoder emits an ANIM chunk even for ultra-short videos.
        twin = frames[0].copy()
        px = twin.getpixel((0, 0))
        twin.putpixel((0, 0), (0, 0, 0) if px[:3] != (0, 0, 0) else (255, 255, 255))
        append = [twin]
    else:
        append = frames[1:]
    buf = io.BytesIO()
    frames[0].save(buf, format="WEBP", save_all=True, append_images=append,
                   duration=_FRAME_MS, loop=0, quality=QUALITY, method=METHOD)
    data = buf.getvalue()
    if not data:
        raise RuntimeError("Pillow produced an empty webp")
    return data
