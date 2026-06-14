"""Multi-model x CPU/GPU benchmark: speed + accuracy.

Holds detection/alignment constant (buffalo_l RetinaFace) and embeds identical
crops with each recognition model, so comparisons isolate recognition. Device is
runtime-detected per platform; an unavailable GPU is skipped + logged.

Usage (from benchmarks/):
    python run_models.py --models buffalo_l,buffalo_s,antelopev2,adaface_ir50 \\
        --devices cpu,gpu [--video V.mov] [--lfw] [--labeled-dir DIR] \\
        [--adaface-ckpt CKPT] [--max-faces 500] [--out results/models.json]
At least one data source (--video / --lfw / --labeled-dir) is required.
"""
import argparse
import json
import platform
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort

from accuracy import labeled_metrics, lfw_metrics, load_labeled
from detect import Detector, crops_from_video
from model_adapters import DeviceUnavailable, build_recognizer


def measure_speed(rec, crops):
    """One pass over crops. Returns (stats, embeddings (N, dim))."""
    t0 = time.perf_counter()
    rec.embed(crops[0])                       # warmup (accelerator compile)
    warmup_s = time.perf_counter() - t0
    per, embs = [], []
    for c in crops:
        t = time.perf_counter()
        e = rec.embed(c)
        per.append(time.perf_counter() - t)
        embs.append(e)
    per = np.asarray(per)
    stats = {
        "warmup_s": round(warmup_s, 3),
        "per_embed_ms_mean": round(1000 * float(per.mean()), 3),
        "per_embed_ms_p95": round(1000 * float(np.percentile(per, 95)), 3),
        "embeds_per_s": round(len(crops) / float(per.sum()), 1),
        "actual_backend": rec.actual_backend,
    }
    return stats, np.asarray(embs, np.float32)


def parity(embs_a, embs_b):
    """Per-crop cosine between two device runs of the same model (unit vectors)."""
    n = min(len(embs_a), len(embs_b))
    if n == 0:
        return {"cosine_mean": None, "cosine_min": None}
    cos = np.sum(embs_a[:n] * embs_b[:n], axis=1)
    return {"cosine_mean": round(float(cos.mean()), 6),
            "cosine_min": round(float(cos.min()), 6)}


def _gpu_name():
    try:
        import torch
        if torch.cuda.is_available():
            return torch.cuda.get_device_name(0)
        if torch.backends.mps.is_available():
            return "Apple GPU (MPS)"
    except Exception:
        pass
    avail = set(ort.get_available_providers())
    if "CUDAExecutionProvider" in avail:
        return "NVIDIA GPU (CUDA)"
    if "CoreMLExecutionProvider" in avail:
        return "Apple GPU / ANE (CoreML)"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="buffalo_l,buffalo_s")
    ap.add_argument("--devices", default="cpu,gpu")
    ap.add_argument("--video", type=Path)
    ap.add_argument("--lfw", action="store_true")
    ap.add_argument("--labeled-dir", type=Path)
    ap.add_argument("--adaface-ckpt")
    ap.add_argument("--max-frames", type=int, default=120)
    ap.add_argument("--max-faces", type=int, default=500)
    ap.add_argument("--lfw-base", type=Path, default=Path("data/lfw"))
    ap.add_argument("--out", default="results/models.json")
    args = ap.parse_args()

    if not (args.video or args.lfw or args.labeled_dir):
        raise SystemExit("need at least one of --video / --lfw / --labeled-dir")
    models = [m for m in args.models.split(",") if m.strip()]
    devices = [d for d in args.devices.split(",") if d.strip()]

    detector = Detector(device="gpu")
    report = {
        "machine": platform.platform(),
        "onnxruntime": ort.__version__,
        "ort_providers_available": list(ort.get_available_providers()),
        "gpu_name": _gpu_name(),
        "detector": {"pack": "buffalo_l", "backend": detector.actual_backend},
        "speed": {}, "accuracy": {"lfw": {}, "labeled_dir": {}},
    }
    try:
        import torch
        report["torch"] = torch.__version__
    except Exception:
        report["torch"] = None

    # Build recognizers per (model, device); record honest skips.
    recs = {}
    for model in models:
        for device in devices:
            try:
                recs[(model, device)] = build_recognizer(model, device, args.adaface_ckpt)
            except DeviceUnavailable as e:
                print(f"[{model}/{device}] skipped — {e}")

    # ---- Speed (+ CPU<->GPU parity) ----
    if args.video:
        crops, detect_ms = crops_from_video(detector, args.video, args.max_frames,
                                             args.max_faces)
        report["detector"]["detect_ms_mean"] = round(detect_ms, 2)
        report["detector"]["faces"] = len(crops)
        print(f"speed crops: {len(crops)} (detect {detect_ms:.1f} ms/frame)")
        embs_by = {}
        for model in models:
            report["speed"].setdefault(model, {})
            for device in devices:
                rec = recs.get((model, device))
                if rec is None:
                    continue
                stats, embs = measure_speed(rec, crops)
                report["speed"][model][device] = stats
                embs_by[(model, device)] = embs
                print(f"[{model}/{device}] {stats['embeds_per_s']} emb/s | "
                      f"{stats['per_embed_ms_mean']}ms | {stats['actual_backend']}")
            if (model, "cpu") in embs_by and (model, "gpu") in embs_by:
                p = parity(embs_by[(model, "cpu")], embs_by[(model, "gpu")])
                report["speed"][model]["parity_cpu_vs_gpu"] = p
                print(f"[{model}] cpu<->gpu cosine mean {p['cosine_mean']} "
                      f"min {p['cosine_min']}")

    def acc_rec(model):
        return recs.get((model, "gpu")) or recs.get((model, "cpu"))

    # ---- LFW accuracy ----
    if args.lfw:
        from lfw import load_pairs
        base, pairs, folds = load_pairs(args.lfw_base)
        crop_cache = {}
        for model in models:
            rec = acc_rec(model)
            if rec is None:
                continue
            print(f"[{model}] LFW: embedding {len(pairs)} pairs ...")
            m = lfw_metrics(detector, rec, base, pairs, folds, crop_cache)
            report["accuracy"]["lfw"][model] = m
            print(f"[{model}] LFW acc {m['accuracy']:.4f}±{m['accuracy_std']:.4f} "
                  f"AUC {m['auc']:.4f} TAR@FAR1e-3 {m['tar_at_far_1e-3']:.4f} "
                  f"(skipped {m['skipped_pairs']})")

    # ---- Labeled-folder accuracy + clustering ----
    if args.labeled_dir:
        crops, labels, names = load_labeled(detector, args.labeled_dir)
        print(f"labeled-dir: {len(crops)} faces over {len(names)} identities")
        for model in models:
            rec = acc_rec(model)
            if rec is None:
                continue
            m = labeled_metrics(rec, crops, labels)
            report["accuracy"]["labeled_dir"][model] = m
            print(f"[{model}] verify acc {m['verification']['accuracy']:.4f} | "
                  f"cluster F1 {m['clustering']['f1']:.4f} ARI "
                  f"{m['clustering']['ari']:.4f}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
