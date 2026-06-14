"""Render a chart dashboard from a run_pipeline.py results JSON.

Needs the raw per-frame series in the JSON (runs produced before the series
were added won't chart — rerun run_pipeline.py). matplotlib is benchmarks-only
(not a backend dependency): pip install matplotlib into the shared venv.

Usage (from benchmarks/):
    python make_charts.py [results/pipeline.json] [--out results/pipeline_charts.png]
"""
import argparse
import json
from pathlib import Path

import numpy as np

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError:
    raise SystemExit("matplotlib not installed: pip install matplotlib")

C_CPU, C_CML = "#f97316", "#7dd3fc"   # orange / framewise brand cyan


def _panel(fig, gs, r, c, title):
    ax = fig.add_subplot(gs[r, c])
    ax.set_facecolor("#0e141b")
    ax.set_title(title, fontsize=10.5, pad=8)
    ax.grid(alpha=0.18, linewidth=0.5)
    for s in ax.spines.values():
        s.set_alpha(0.25)
    return ax


def model_charts(models_json="results/models.json",
                 out="results/model_charts.png"):
    """Three panels from run_models.py output: embeds/s (model x device),
    LFW accuracy, and a speed-vs-accuracy scatter."""
    rep = json.loads(Path(models_json).read_text())
    speed, lfw = rep.get("speed", {}), rep.get("accuracy", {}).get("lfw", {})
    models = list(speed.keys()) or list(lfw.keys())
    devices = sorted({d for m in speed.values() for d in m
                      if d != "parity_cpu_vs_gpu"})

    fig, ax = plt.subplots(1, 3, figsize=(16, 5))
    # Panel 1: throughput bars grouped by device
    x = np.arange(len(models))
    w = 0.8 / max(len(devices), 1)
    for i, dev in enumerate(devices):
        vals = [speed.get(m, {}).get(dev, {}).get("embeds_per_s", 0) for m in models]
        ax[0].bar(x + i * w, vals, w, label=dev)
    ax[0].set_xticks(x + w * (len(devices) - 1) / 2)
    ax[0].set_xticklabels(models, rotation=30, ha="right")
    ax[0].set_ylabel("embeds / s"); ax[0].set_title("Throughput"); ax[0].legend()

    # Panel 2: LFW accuracy bars
    accs = [lfw.get(m, {}).get("accuracy", 0) for m in models]
    ax[1].bar(models, accs, color="tab:green")
    ax[1].set_ylim(0, 1); ax[1].set_ylabel("LFW accuracy")
    ax[1].set_title("Accuracy"); ax[1].tick_params(axis="x", rotation=30)

    # Panel 3: speed vs accuracy scatter (fastest device per model)
    for m in models:
        devs = speed.get(m, {})
        best = max((d.get("embeds_per_s", 0) for k, d in devs.items()
                    if k != "parity_cpu_vs_gpu"), default=0)
        acc = lfw.get(m, {}).get("accuracy", 0)
        ax[2].scatter(best, acc); ax[2].annotate(m, (best, acc))
    ax[2].set_xlabel("embeds / s (best device)"); ax[2].set_ylabel("LFW accuracy")
    ax[2].set_title("Speed vs accuracy")

    fig.tight_layout()
    fig.savefig(out, dpi=120)
    print(f"wrote {out}")


def main():
    import sys
    if "--models" in sys.argv:
        i = sys.argv.index("--models")
        path = sys.argv[i + 1] if i + 1 < len(sys.argv) else "results/models.json"
        model_charts(path)
        return

    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="?", default="results/pipeline.json", type=Path)
    ap.add_argument("--out", default="results/pipeline_charts.png", type=Path)
    args = ap.parse_args()

    d = json.loads(args.results.read_text())
    runs = d.get("runs", {})
    if not {"cpu", "coreml"} <= runs.keys():
        raise SystemExit("need both cpu and coreml runs in the results JSON")
    if "per_frame_ms" not in runs["cpu"]:
        raise SystemExit("results JSON has no per-frame series — rerun run_pipeline.py")
    cpu_ms = np.array(runs["cpu"]["per_frame_ms"])
    cml_ms = np.array(runs["coreml"]["per_frame_ms"])
    cpu_faces = np.array(runs["cpu"]["faces_per_frame"])
    cml_faces = np.array(runs["coreml"]["faces_per_frame"])
    cos = np.array(d.get("parity_cpu_vs_coreml", {}).get("cosines", []))

    plt.style.use("dark_background")
    fig = plt.figure(figsize=(15, 9.5), facecolor="#0b0f14")
    fig.suptitle(f"Framewise detect+embed: CPU vs CoreML — {Path(d['video']).name} "
                 f"({d['frames']} frames @1280px, {int(cpu_faces.sum())} faces)",
                 fontsize=13, y=0.985)
    gs = fig.add_gridspec(2, 3, hspace=0.42, wspace=0.32,
                          left=0.06, right=0.97, top=0.90, bottom=0.08)

    ax = _panel(fig, gs, 0, 0, "Per-frame latency (log scale)")
    ax.plot(cpu_ms, color=C_CPU, lw=1.4, label="CPU")
    ax.plot(cml_ms, color=C_CML, lw=1.4, label="CoreML")
    ax.set_yscale("log")
    ax.set_xlabel("frame index", fontsize=9)
    ax.set_ylabel("ms / frame", fontsize=9)
    ax.legend(fontsize=9, framealpha=0.2)

    ax = _panel(fig, gs, 0, 1, "Latency distribution")
    bins = np.geomspace(min(cml_ms.min(), cpu_ms.min()) * 0.9,
                        max(cpu_ms.max(), cml_ms.max()) * 1.1, 40)
    ax.hist(cpu_ms, bins=bins, color=C_CPU, alpha=0.75, label="CPU")
    ax.hist(cml_ms, bins=bins, color=C_CML, alpha=0.75, label="CoreML")
    ax.set_xscale("log")
    ax.set_xlabel("ms / frame (log)", fontsize=9)
    ax.set_ylabel("frames", fontsize=9)
    ax.legend(fontsize=9, framealpha=0.2)

    ax = _panel(fig, gs, 0, 2, "Throughput")
    fps_cpu = 1000 * len(cpu_ms) / cpu_ms.sum()
    fps_cml = 1000 * len(cml_ms) / cml_ms.sum()
    bars = ax.bar(["CPU", "CoreML"], [fps_cpu, fps_cml],
                  color=[C_CPU, C_CML], width=0.55)
    for b, v in zip(bars, [fps_cpu, fps_cml]):
        ax.text(b.get_x() + b.get_width() / 2, v + 0.12, f"{v:.2f} fps",
                ha="center", fontsize=10)
    ax.text(0.5, 0.86, f"{fps_cml / fps_cpu:.1f}x faster",
            transform=ax.transAxes, ha="center", fontsize=14, color=C_CML)
    ax.set_ylabel("frames / second", fontsize=9)
    ax.set_ylim(0, fps_cml * 1.25)

    ax = _panel(fig, gs, 1, 0, "Latency vs faces in frame")
    for f_arr, ms_arr, col, lbl in ((cpu_faces, cpu_ms, C_CPU, "CPU"),
                                    (cml_faces, cml_ms, C_CML, "CoreML")):
        ax.scatter(f_arr, ms_arr, s=14, color=col, alpha=0.7, label=lbl)
        if len(np.unique(f_arr)) > 1:
            k, b = np.polyfit(f_arr, ms_arr, 1)
            xs = np.array([f_arr.min(), f_arr.max()])
            ax.plot(xs, k * xs + b, color=col, lw=1, ls="--", alpha=0.8)
            ax.text(xs[-1], k * xs[-1] + b, f" {k:.0f} ms/face",
                    color=col, fontsize=8.5, va="center")
    ax.set_xlabel("faces detected in frame", fontsize=9)
    ax.set_ylabel("ms / frame", fontsize=9)
    ax.legend(fontsize=9, framealpha=0.2, loc="upper left")

    ax = _panel(fig, gs, 1, 1, "Embedding parity: cosine(CPU, CoreML) per face")
    if len(cos):
        ax.hist(cos, bins=60, color="#34d399", alpha=0.9)
        ax.axvline(cos.min(), color="#f87171", lw=1, ls="--")
        ax.text(cos.min(), ax.get_ylim()[1] * 0.55, f"  min {cos.min():.4f}",
                color="#f87171", fontsize=9, rotation=90, va="center")
        ax.text(0.04, 0.88, f"mean {cos.mean():.5f}\nn = {len(cos)}",
                transform=ax.transAxes, fontsize=9.5, va="top")
    else:
        ax.text(0.5, 0.5, "no parity data", transform=ax.transAxes, ha="center")
    ax.set_xlabel("cosine similarity", fontsize=9)
    ax.set_ylabel("faces", fontsize=9)

    ax = _panel(fig, gs, 1, 2, "Total wall time (this run, excl. decode)")
    tot_cpu = cpu_ms.sum() / 1000 + runs["cpu"]["warmup_s"]
    tot_cml = cml_ms.sum() / 1000 + runs["coreml"]["warmup_s"]
    bars = ax.barh(["CPU", "CoreML"], [tot_cpu, tot_cml],
                   color=[C_CPU, C_CML], height=0.5)
    for b, v in zip(bars, [tot_cpu, tot_cml]):
        ax.text(v + tot_cpu * 0.015, b.get_y() + b.get_height() / 2,
                f"{v:.1f}s", va="center", fontsize=10)
    ax.set_xlabel("seconds (incl. warmup)", fontsize=9)
    ax.set_xlim(0, tot_cpu * 1.18)
    ax.invert_yaxis()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=150, facecolor=fig.get_facecolor())
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
