"""CPU vs accelerator (CoreML on this Mac) benchmark of detect+embed.

Decodes a video once (even time sampling, 1280px width — the production
detection-frame convention from media/frames.py), then runs insightface
buffalo_l detect+embed over the SAME frames per provider config, reporting
warmup, throughput, and cross-provider embedding parity. Parity matters more
than speed: cosine drift between providers feeds directly into the clustering
thresholds in faces/cluster_config.py.

The video file is provided by the caller and is never copied or committed;
results go to the gitignored results/ directory.

Usage (from benchmarks/):
    python run_pipeline.py /path/to/video.mov [--max-frames 120] \
        [--providers cpu,coreml] [--out results/pipeline.json]
"""
import argparse
import json
import platform
import time
from pathlib import Path

import cv2
import numpy as np
from insightface.app import FaceAnalysis

import onnxruntime as ort

# Provider configs to compare. Trailing CPU entry in "coreml" is the standard
# ORT fallback for ops the accelerator can't run; "actual_providers" in the
# report shows what each model session really used.
PROVIDER_CONFIGS = {
    "cpu": ["CPUExecutionProvider"],
    "coreml": ["CoreMLExecutionProvider", "CPUExecutionProvider"],
}


def decode_frames(path: Path, max_frames: int, width: int = 1280):
    """Evenly sampled frames resized to `width` (production detection size).
    Returns (frames, decode_seconds)."""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise SystemExit(f"cannot open video: {path}")
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    idxs = np.unique(np.linspace(0, max(total - 1, 0),
                                 min(max_frames, max(total, 1))).astype(int))
    frames = []
    t0 = time.perf_counter()
    for i in idxs:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
        ok, frame = cap.read()
        if not ok:
            continue
        h, w = frame.shape[:2]
        if w > width:
            frame = cv2.resize(frame, (width, int(h * width / w)),
                               interpolation=cv2.INTER_AREA)
        frames.append(frame)
    cap.release()
    if not frames:
        raise SystemExit("no frames decoded")
    return frames, time.perf_counter() - t0


def run_provider(providers: list[str], frames: list[np.ndarray]):
    """One full pass over `frames`. Returns (stats, per-frame detections)."""
    app = FaceAnalysis(name="buffalo_l", providers=providers)
    # ctx_id must be >= 0 to keep an accelerator: insightface prepare(ctx_id<0)
    # force-resets every session to CPU (same gotcha as faces/model.py).
    app.prepare(ctx_id=-1 if providers[0] == "CPUExecutionProvider" else 0,
                det_size=(640, 640))
    actual = sorted({p for m in app.models.values()
                     for p in m.session.get_providers()})
    t0 = time.perf_counter()
    app.get(frames[0])                       # accelerator compile/warmup
    warmup_s = time.perf_counter() - t0
    per_frame, detections, n_faces = [], [], 0
    for f in frames:
        t = time.perf_counter()
        faces = app.get(f)
        per_frame.append(time.perf_counter() - t)
        n_faces += len(faces)
        detections.append([{"bbox": fc.bbox.tolist(),
                            "score": float(fc.det_score),
                            "emb": fc.normed_embedding.astype(np.float32)}
                           for fc in faces])
    total_s = float(np.sum(per_frame))
    stats = {
        "requested_providers": providers,
        "actual_providers": actual,
        "warmup_s": round(warmup_s, 3),
        "total_s": round(total_s, 3),
        "frames": len(frames),
        "fps": round(len(frames) / total_s, 2),
        "faces": n_faces,
        "per_frame_ms_mean": round(1000 * float(np.mean(per_frame)), 1),
        "per_frame_ms_p95": round(1000 * float(np.percentile(per_frame, 95)), 1),
        # raw series for make_charts.py
        "per_frame_ms": [round(1000 * t, 1) for t in per_frame],
        "faces_per_frame": [len(d) for d in detections],
    }
    return stats, detections


def _iou(a, b) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    iy = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = ix * iy
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / union if union > 0 else 0.0


def parity(det_a, det_b) -> dict:
    """Match faces across providers per frame by bbox IoU >= 0.5; cosine of
    matched embedding pairs (unit vectors, so cosine == dot)."""
    cos, mismatched_frames = [], 0
    for fa, fb in zip(det_a, det_b):
        if len(fa) != len(fb):
            mismatched_frames += 1
        for f1 in fa:
            best, mate = 0.0, None
            for f2 in fb:
                v = _iou(f1["bbox"], f2["bbox"])
                if v > best:
                    best, mate = v, f2
            if mate is not None and best >= 0.5:
                cos.append(float(np.dot(f1["emb"], mate["emb"])))
    if not cos:
        return {"matched_faces": 0, "frames_with_count_mismatch": mismatched_frames}
    return {"matched_faces": len(cos),
            "frames_with_count_mismatch": mismatched_frames,
            "cosine_mean": round(float(np.mean(cos)), 6),
            "cosine_p05": round(float(np.percentile(cos, 5)), 6),
            "cosine_min": round(float(np.min(cos)), 6),
            # raw pairs for make_charts.py
            "cosines": [round(c, 6) for c in cos]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("--max-frames", type=int, default=120)
    ap.add_argument("--providers", default="cpu,coreml",
                    help="comma-separated subset of: " + ",".join(PROVIDER_CONFIGS))
    ap.add_argument("--out", default="results/pipeline.json")
    args = ap.parse_args()

    names = [n for n in args.providers.split(",") if n.strip()]
    unknown = [n for n in names if n not in PROVIDER_CONFIGS]
    if unknown:
        raise SystemExit(f"unknown providers {unknown}; choose from {list(PROVIDER_CONFIGS)}")
    available = set(ort.get_available_providers())
    frames, decode_s = decode_frames(args.video, args.max_frames)
    print(f"video: {args.video.name}  frames: {len(frames)} @1280px  "
          f"decode: {decode_s:.1f}s")

    report = {"video": str(args.video), "frames": len(frames),
              "decode_s": round(decode_s, 1),
              "machine": platform.platform(),
              "onnxruntime": ort.__version__, "runs": {}}
    detections = {}
    for name in names:
        cfg = PROVIDER_CONFIGS[name]
        if cfg[0] not in available:
            print(f"[{name}] skipped — {cfg[0]} not available")
            continue
        print(f"[{name}] running {len(frames)} frames ...")
        stats, det = run_provider(cfg, frames)
        report["runs"][name] = stats
        detections[name] = det
        print(f"[{name}] warmup {stats['warmup_s']}s | {stats['fps']} fps | "
              f"{stats['per_frame_ms_mean']}ms/frame (p95 {stats['per_frame_ms_p95']}) | "
              f"{stats['faces']} faces | actual: {','.join(stats['actual_providers'])}")

    if {"cpu", "coreml"} <= detections.keys():
        report["parity_cpu_vs_coreml"] = parity(detections["cpu"], detections["coreml"])
        r = report["parity_cpu_vs_coreml"]
        print(f"parity: {r.get('matched_faces')} matched faces | "
              f"cosine mean {r.get('cosine_mean')} min {r.get('cosine_min')} | "
              f"{r.get('frames_with_count_mismatch')} frames with count mismatch")
        a, b = report["runs"]["cpu"], report["runs"]["coreml"]
        print(f"speedup (coreml vs cpu): {a['total_s'] / b['total_s']:.2f}x")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
