"""Visual reference: render face detections onto a video.

Runs buffalo_l on every Nth frame and writes an annotated mp4 (bounding boxes
colored by det_score, 5-point landmarks, per-frame face-count HUD) plus stills
at the 1/4, 1/2, and 3/4 marks. Diagnostic tool only — not part of the scan
pipeline or the benchmarks. opencv-python-headless has no GUI, so output is a
file, not a window. Input videos are read in place; keep outputs out of git
(default output dir is the gitignored benchmarks/results/).

Usage (repo root, backend venv active):
    python scripts/annotate_faces.py /path/to/video.mov [--step 4] [--cpu]
"""
import argparse
import time
from pathlib import Path

import cv2
from insightface.app import FaceAnalysis

GREEN = (80, 220, 100)
YELLOW = (60, 200, 240)
WHITE = (235, 235, 235)


def draw_faces(frame, faces):
    for f in faces:
        x1, y1, x2, y2 = f.bbox.astype(int)
        color = GREEN if f.det_score >= 0.65 else YELLOW
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
        label = f"{f.det_score:.2f}"
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        cv2.rectangle(frame, (x1, y1 - th - 6), (x1 + tw + 4, y1), color, -1)
        cv2.putText(frame, label, (x1 + 2, y1 - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (20, 20, 20), 1, cv2.LINE_AA)
        if f.kps is not None:
            for px, py in f.kps.astype(int):
                cv2.circle(frame, (px, py), 2, color, -1)
    return frame


def hud(frame, t, n):
    cv2.rectangle(frame, (8, 8), (268, 38), (15, 18, 22), -1)
    cv2.putText(frame, f"t={t:6.2f}s   faces: {n}", (16, 30),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, WHITE, 1, cv2.LINE_AA)
    return frame


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("--step", type=int, default=4,
                    help="detect+render every Nth frame (default 4)")
    ap.add_argument("--width", type=int, default=1280,
                    help="output width (production detection size)")
    ap.add_argument("--out-dir", type=Path, default=Path("benchmarks/results"))
    ap.add_argument("--cpu", action="store_true",
                    help="force CPU (default prefers CoreML)")
    args = ap.parse_args()

    providers = (["CPUExecutionProvider"] if args.cpu
                 else ["CoreMLExecutionProvider", "CPUExecutionProvider"])
    app = FaceAnalysis(name="buffalo_l", providers=providers)
    # ctx_id >= 0 keeps the accelerator (same gotcha as faces/model.py)
    app.prepare(ctx_id=-1 if args.cpu else 0, det_size=(640, 640))

    cap = cv2.VideoCapture(str(args.video))
    if not cap.isOpened():
        raise SystemExit(f"cannot open video: {args.video}")
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = total / src_fps
    still_frames = {int(f * total) // args.step * args.step for f in (0.25, 0.5, 0.75)}

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_video = args.out_dir / f"{args.video.stem}_faces.mp4"
    writer = None
    idx, rendered, t0 = 0, 0, time.perf_counter()
    while True:
        if not cap.grab():                   # cheap sequential skip
            break
        if idx % args.step:
            idx += 1
            continue
        ok, frame = cap.retrieve()
        if not ok:
            break
        h, w = frame.shape[:2]
        if w > args.width:
            frame = cv2.resize(frame, (args.width, int(h * args.width / w)),
                               interpolation=cv2.INTER_AREA)
        faces = app.get(frame)
        t = idx / src_fps
        frame = hud(draw_faces(frame, faces), t, len(faces))
        if writer is None:
            writer = cv2.VideoWriter(str(out_video),
                                     cv2.VideoWriter_fourcc(*"mp4v"),
                                     src_fps / args.step,
                                     (frame.shape[1], frame.shape[0]))
        writer.write(frame)
        if idx in still_frames:
            cv2.imwrite(str(args.out_dir / f"{args.video.stem}_faces_t{t:.0f}s.png"),
                        frame)
        rendered += 1
        if rendered % 100 == 0:
            print(f"  {rendered} frames rendered ({t:.1f}/{duration:.1f}s)")
        idx += 1
    cap.release()
    if writer:
        writer.release()
    print(f"done: {rendered} frames in {time.perf_counter() - t0:.0f}s")
    print(f"wrote {out_video} ({out_video.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
