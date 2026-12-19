"""Webcam / video test window: live boxes, track IDs, face status, zones, lines, events, FPS.

Examples
--------
  python -m app.tools.webcam_test --list-devices
  python -m app.tools.webcam_test --device 0                      # local only, nothing sent
  python -m app.tools.webcam_test --device 0 --demo-line          # vertical test line in the middle
  python -m app.tools.webcam_test --source clip.mp4 --config config/cameras.local.yaml --camera "Gate"
  python -m app.tools.webcam_test --device 0 --camera-id <uuid> --send   # real events to the backend

Keys: q / Esc quit · p pause · t send a test event · c clear the event log
"""

import argparse
import sys
import time
import uuid

import cv2
import psutil

from app.backend_client.client import BackendClient, BackendError
from app.backend_client.delivery import DeliveryWorker
from app.backend_client.sync import EnrollmentSync, FileConfigProvider
from app.camera.capture import CaptureWorker, list_local_devices
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.detection.detector import YoloDetector
from app.event_processing.queue import EventQueue
from app.pipeline.annotate import draw_overlay
from app.pipeline.processor import CameraProcessor
from app.recognition.face import FaceAnalyzer
from app.recognition.identity import Gallery
from app.recognition.store import BiometricStore, BiometricStoreError
from app.schemas.models import CameraConfig, CrossingLine, EngineEvent, EventType


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--device", type=int, default=0, help="webcam index (default 0)")
    src.add_argument("--source", help="video file or stream URL instead of a webcam")
    ap.add_argument("--list-devices", action="store_true", help="probe webcam indices and exit")
    ap.add_argument("--camera-id", help="backend camera UUID (zones/lines are loaded from the backend)")
    ap.add_argument("--config", help="local YAML with cameras (alternative to --camera-id)")
    ap.add_argument("--camera", help="camera name inside --config")
    ap.add_argument("--send", action="store_true", help="deliver events to the backend (needs --camera-id)")
    ap.add_argument("--demo-line", action="store_true", help="add a vertical test line in the middle; walking towards the LEFT edge = ENTRY")
    ap.add_argument("--no-face", action="store_true", help="disable face recognition")
    ap.add_argument("--fps", type=float, help="processing FPS (default TARGET_FPS)")
    return ap.parse_args(argv)


def load_camera(args, settings, client) -> CameraConfig:
    cam: CameraConfig | None = None
    if args.camera_id and client:
        try:
            cam = next((c for c in client.camera_configs() if str(c.id) == args.camera_id), None)
        except BackendError as exc:
            print(f"! backend config unavailable ({exc}); continuing without zones")
    elif args.config:
        cams = FileConfigProvider(args.config).fetch()
        cam = next((c for c in cams if not args.camera or c.name == args.camera), None)
    if cam is None:
        cam = CameraConfig(id=uuid.UUID(args.camera_id) if args.camera_id else uuid.uuid4(), name="webcam-test",
                           camera_type="WEBCAM", source_identifier=str(args.device))
    if args.demo_line:
        cam.crossing_lines.append(CrossingLine(line_id="demo", name="demo line", start=(0.5, 0.05), end=(0.5, 0.95),
                                               entry_side="right"))
    if args.fps:
        cam.processing_config = {**cam.processing_config, "fps": args.fps}
    return cam


def main(argv=None) -> int:
    args = parse_args(argv)
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)
    if args.list_devices:
        for d in list_local_devices():
            print(d)
        return 0
    if args.send and not (args.camera_id and settings.BACKEND_API_KEY):
        print("--send needs --camera-id and BACKEND_API_KEY in .env")
        return 2

    client = BackendClient(settings.BACKEND_URL, settings.BACKEND_API_KEY) if settings.BACKEND_API_KEY else None
    camera = load_camera(args, settings, client)
    source = args.source if args.source else (int(camera.source_identifier)
                                              if (camera.source_identifier or "").isdigit() else args.device)

    queue, delivery = None, None
    sent: list[EngineEvent] = []
    if args.send:
        queue = EventQueue(settings.queue_path, settings.QUEUE_MAX_EVENTS)
        delivery = DeliveryWorker(queue, client)
        delivery.start()

    def sink(event: EngineEvent, evidence):
        sent.append(event)
        if queue is not None:
            queue.put(event.to_backend(), evidence)

    face, gallery, sync = None, Gallery(), None
    if not args.no_face and settings.FACE_RECOGNITION_ENABLED:
        try:
            store = BiometricStore(settings.biometrics_dir, settings.DATA_ENCRYPTION_KEY, settings.ENGINE_NAME)
            face = FaceAnalyzer(str(settings.model_path(settings.FACE_DETECTOR_MODEL)),
                                str(settings.model_path(settings.FACE_RECOGNIZER_MODEL)),
                                score_threshold=settings.FACE_DETECTION_SCORE, min_size=settings.FACE_MIN_SIZE_PX,
                                min_sharpness=settings.FACE_MIN_SHARPNESS)
            sync = EnrollmentSync(client, store, gallery)
            sync.sync()
        except (BiometricStoreError, cv2.error) as exc:
            print(f"! face recognition disabled: {exc}")

    detector = YoloDetector(str(settings.model_path(settings.YOLO_MODEL)), device=settings.INFERENCE_DEVICE,
                            person_confidence=settings.PERSON_CONFIDENCE,
                            detect_phones=settings.PHONE_DETECTION_ENABLED)
    detector.warmup()
    capture = CaptureWorker(source, width=settings.FRAME_WIDTH, height=settings.FRAME_HEIGHT,
                            fps=settings.CAPTURE_FPS, name="webcam-test")
    capture.start()
    proc = CameraProcessor(camera, capture, detector, settings, sink, face_analyzer=face, gallery=gallery,
                           labels=sync.labels if sync else {})
    proc_proc = psutil.Process()
    psutil.cpu_percent(None)

    print(f"Camera {camera.name}: {len(camera.zone_regions)} zones, {len(camera.crossing_lines)} lines, "
          f"face={'on' if face else 'off'} ({len(gallery)} enrolled), sending={'yes' if args.send else 'no'}")
    print("Keys: q quit, p pause, t test event, c clear log")
    window = "AI engine test (no recording)"
    cv2.namedWindow(window, cv2.WINDOW_NORMAL)
    last_seq, paused, min_interval, last_ts = 0, False, 1.0 / proc.target_fps, 0.0
    shown = None
    try:
        while True:
            frame = capture.latest(newer_than=last_seq, timeout=0.2)
            if frame is not None and not paused and frame.timestamp - last_ts >= min_interval:
                last_seq, last_ts = frame.seq, frame.timestamp
                proc.process_frame(frame.image, frame.timestamp)
                hud = {
                    "capture": f"{capture.stats.measured_fps:.1f} fps {capture.stats.resolution}",
                    "cpu": f"{psutil.cpu_percent(None):.0f}%  mem {proc_proc.memory_info().rss / 1e6:.0f} MB",
                    "device": detector.device,
                    "events": f"{len(sent)} {'queued for backend' if args.send else 'local only'}"
                              + (f" (queue {queue.stats()['pending']})" if queue else ""),
                }
                shown = draw_overlay(frame.image, proc, hud)
            elif frame is None and not capture.stats.connected:
                proc._check_connection()
            if shown is not None:
                cv2.imshow(window, shown)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27) or cv2.getWindowProperty(window, cv2.WND_PROP_VISIBLE) < 1:
                break
            if key == ord("p"):
                paused = not paused
            elif key == ord("c"):
                proc.emitter.log.clear()
            elif key == ord("t"):
                proc.emitter.emit_simple(EventType.PERSON_DETECTED, None, time.time(), 0.99,
                                         {"test_event": True, "source": "webcam_test"}, review_hint="PENDING_REVIEW")
    finally:
        proc.finish()
        capture.stop()
        cv2.destroyAllWindows()
        if delivery:
            delivery.process_once()
            delivery.stop()
            print(f"Delivery: {delivery.snapshot()}")
        print(f"Events emitted: {len(sent)}; suppressed duplicates: {proc.emitter.suppressed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
