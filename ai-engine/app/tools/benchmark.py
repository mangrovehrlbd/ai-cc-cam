"""CPU benchmark of the processing stages (no camera needed).

  python -m app.tools.benchmark                    # Ultralytics sample images, 640x480
  python -m app.tools.benchmark --video clip.mp4 --frames 300
  python -m app.tools.benchmark --device cuda:0

Writes data/benchmark_report.json and data/benchmark_report.md.
"""

import argparse
import json
import platform
import sys
import time
import uuid
from pathlib import Path

import cv2
import numpy as np
import psutil

from app.core.config import get_settings
from app.detection.detector import YoloDetector
from app.recognition.face import FaceAnalyzer
from app.tracking.tracker import ByteTrackTracker


def sample_frames(video: str | None, n: int, w: int, h: int) -> list[np.ndarray]:
    if video:
        cap = cv2.VideoCapture(video)
        frames = []
        while len(frames) < n:
            ok, f = cap.read()
            if not ok:
                break
            frames.append(cv2.resize(f, (w, h)))
        cap.release()
        return frames
    import ultralytics

    assets = Path(ultralytics.__file__).parent / "assets"
    imgs = [cv2.resize(cv2.imread(str(p)), (w, h)) for p in sorted(assets.glob("*.jpg"))]
    return [imgs[i % len(imgs)] for i in range(n)]


def stats(values: list[float]) -> dict:
    a = np.array(values) if values else np.zeros(1)
    return {"mean_ms": round(float(a.mean()), 2), "p50_ms": round(float(np.percentile(a, 50)), 2),
            "p95_ms": round(float(np.percentile(a, 95)), 2), "max_ms": round(float(a.max()), 2), "n": len(values)}


def main(argv=None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--video")
    ap.add_argument("--frames", type=int, default=100)
    ap.add_argument("--device", default=s.INFERENCE_DEVICE)
    ap.add_argument("--model", default=s.YOLO_MODEL)
    ap.add_argument("--imgsz", type=int, default=s.INFERENCE_IMGSZ)
    args = ap.parse_args(argv)

    frames = sample_frames(args.video, args.frames, s.FRAME_WIDTH, s.FRAME_HEIGHT)
    if not frames:
        print("no frames")
        return 1
    det = YoloDetector(str(s.model_path(args.model)), device=args.device, imgsz=args.imgsz,
                       person_confidence=s.PERSON_CONFIDENCE)
    det.warmup()
    tracker = ByteTrackTracker(frame_rate=s.TARGET_FPS)
    face = None
    if s.model_path(s.FACE_DETECTOR_MODEL).exists() and s.model_path(s.FACE_RECOGNIZER_MODEL).exists():
        face = FaceAnalyzer(str(s.model_path(s.FACE_DETECTOR_MODEL)), str(s.model_path(s.FACE_RECOGNIZER_MODEL)),
                            score_threshold=s.FACE_DETECTION_SCORE, min_size=s.FACE_MIN_SIZE_PX,
                            min_sharpness=s.FACE_MIN_SHARPNESS)

    t_det, t_trk, t_face, t_total, persons = [], [], [], [], []
    proc = psutil.Process()
    psutil.cpu_percent(None)
    cpu_start = proc.cpu_times()
    wall_start = time.perf_counter()
    for img in frames:
        t0 = time.perf_counter()
        r = det.detect(img)
        t1 = time.perf_counter()
        boxes = tracker.update(r.persons, img.shape[:2])
        t2 = time.perf_counter()
        if face is not None:
            for b in boxes[:3]:  # face checks are rate-limited per track in the real pipeline
                f0 = time.perf_counter()
                face.analyze_person(img, b.xyxy)
                t_face.append((time.perf_counter() - f0) * 1000)
        t3 = time.perf_counter()
        t_det.append((t1 - t0) * 1000)
        t_trk.append((t2 - t1) * 1000)
        t_total.append((t3 - t0) * 1000)
        persons.append(len(r.persons))
    wall = time.perf_counter() - wall_start
    cpu_end = proc.cpu_times()
    cpu_pct = 100 * ((cpu_end.user - cpu_start.user) + (cpu_end.system - cpu_start.system)) / wall / psutil.cpu_count()

    total = stats(t_total)
    report = {
        "id": uuid.uuid4().hex[:8],
        "machine": {"platform": platform.platform(), "processor": platform.processor(),
                    "cpu_count": psutil.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 1e9, 1)},
        "config": {"model": args.model, "device": det.device, "imgsz": args.imgsz,
                   "frame": f"{s.FRAME_WIDTH}x{s.FRAME_HEIGHT}", "frames": len(frames),
                   "source": args.video or "ultralytics sample images"},
        "detection": stats(t_det),
        "tracking": stats(t_trk),
        "face_per_person": stats(t_face),
        "pipeline_worst_case": total,
        "avg_persons_per_frame": round(float(np.mean(persons)), 2),
        "max_fps_single_camera": round(1000 / total["mean_ms"], 1),
        "cameras_at_8fps_estimate": round(1000 / total["mean_ms"] / 8, 1),
        "process_cpu_percent_of_machine": round(cpu_pct, 1),
        "rss_mb": round(proc.memory_info().rss / 1e6),
    }
    out = s.DATA_DIR
    out.mkdir(parents=True, exist_ok=True)
    (out / "benchmark_report.json").write_text(json.dumps(report, indent=2))
    md = [f"# Benchmark ({report['config']['device']}, {report['config']['model']})", "",
          f"Machine: {report['machine']['processor'] or report['machine']['platform']}, "
          f"{report['machine']['cpu_count']} logical CPUs, {report['machine']['ram_gb']} GB RAM", "",
          "| stage | mean ms | p95 ms |", "|---|---|---|"]
    for k in ("detection", "tracking", "face_per_person", "pipeline_worst_case"):
        md.append(f"| {k} | {report[k]['mean_ms']} | {report[k]['p95_ms']} |")
    md += ["", f"Max FPS (one camera, every frame face-checked): **{report['max_fps_single_camera']}**",
           f"Estimated cameras at 8 FPS: **{report['cameras_at_8fps_estimate']}**",
           f"Process CPU: {report['process_cpu_percent_of_machine']}% of machine, RSS {report['rss_mb']} MB"]
    (out / "benchmark_report.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
