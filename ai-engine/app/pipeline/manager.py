"""EngineManager: owns every long-running component of the engine.

* Shared YOLO detector and face analyzer (one model instance for all cameras).
* StreamRegistry so a physical stream is opened once, even if configured twice.
* Config sync: cameras are started / restarted (config_version changed) / stopped to match the
  backend (or the local YAML file).
* Enrolment sync, camera health and engine status reports, event delivery worker.
"""

import hashlib
import logging
import threading
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import cv2
import numpy as np
import psutil

from app.backend_client.client import BackendClient, BackendError
from app.backend_client.delivery import DeliveryWorker
from app.backend_client.sync import BackendConfigProvider, ConfigProvider, EnrollmentSync, FileConfigProvider
from app.camera.capture import CaptureWorker, StreamRegistry, open_capture, resolve_source
from app.core.config import Settings
from app.event_processing.queue import EventQueue
from app.pipeline.processor import CameraProcessor
from app.recognition.enrollment import EnrollmentOutcome, enroll
from app.recognition.face import MODEL_NAME, MODEL_VERSION, FaceAnalyzer
from app.recognition.identity import Gallery
from app.recognition.store import BiometricStore, BiometricStoreError
from app.schemas.models import CameraConfig, EngineEvent, EventType

logger = logging.getLogger(__name__)


def _stream_name(key: str) -> str:
    """Log-safe stream label (never contains the URL or credentials)."""
    return "stream-" + hashlib.sha256(key.encode()).hexdigest()[:8]


class EngineManager:
    def __init__(
        self,
        settings: Settings,
        *,
        client: BackendClient | None = None,
        detector=None,
        face_analyzer: FaceAnalyzer | None = None,
        config_provider: ConfigProvider | None = None,
        queue: EventQueue | None = None,
        opener=open_capture,
        start_delivery: bool = True,
    ):
        self.s = settings
        self.started_at = time.time()
        self.client = client
        if self.client is None and settings.BACKEND_API_KEY:
            self.client = BackendClient(settings.BACKEND_URL, settings.BACKEND_API_KEY,
                                        timeout=settings.BACKEND_TIMEOUT_SECONDS, verify=settings.BACKEND_VERIFY_TLS)
        self.queue = queue or EventQueue(settings.queue_path, settings.QUEUE_MAX_EVENTS)
        self.delivery = (DeliveryWorker(self.queue, self.client, batch_size=settings.QUEUE_BATCH_SIZE,
                                        max_backoff=settings.DELIVERY_MAX_BACKOFF_SECONDS)
                         if self.client is not None and start_delivery else None)
        if config_provider is None:
            if settings.CONFIG_SOURCE == "file" or self.client is None:
                config_provider = FileConfigProvider(settings.LOCAL_CONFIG_PATH)
            else:
                config_provider = BackendConfigProvider(self.client, settings.DATA_DIR / "camera_config.cache",
                                                        settings.DATA_ENCRYPTION_KEY)
        self.config_provider = config_provider

        self._detector = detector
        self.face = face_analyzer
        self.store: BiometricStore | None = None
        self.gallery = Gallery()
        self.enrollment_sync: EnrollmentSync | None = None
        self.opener = opener
        self.registry = StreamRegistry(self._make_worker)
        self.processors: dict[uuid.UUID, CameraProcessor] = {}
        self.configs: dict[uuid.UUID, CameraConfig] = {}
        self.paused: set[uuid.UUID] = set()  # stopped manually through the control API
        self.camera_errors: dict[uuid.UUID, str] = {}
        self.last_config_sync: float | None = None
        self.last_config_error: str | None = None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._supervisor: threading.Thread | None = None
        self._enroll_lock = threading.Lock()
        psutil.cpu_percent(interval=None)  # prime: the first reading is always 0

    # ------------------------------------------------------------------ components
    @property
    def detector(self):
        if self._detector is None:
            from app.detection.detector import YoloDetector

            self._detector = YoloDetector(
                str(self.s.model_path(self.s.YOLO_MODEL)), device=self.s.INFERENCE_DEVICE,
                imgsz=self.s.INFERENCE_IMGSZ, person_confidence=self.s.PERSON_CONFIDENCE,
                phone_confidence=self.s.PHONE_CONFIDENCE, detect_phones=self.s.PHONE_DETECTION_ENABLED,
                half=self.s.USE_HALF_PRECISION)
            self._detector.warmup()
        return self._detector

    def _init_face(self) -> None:
        if not self.s.FACE_RECOGNITION_ENABLED:
            logger.info("Face recognition disabled by configuration")
            return
        try:
            self.store = BiometricStore(self.s.biometrics_dir, self.s.DATA_ENCRYPTION_KEY, self.s.ENGINE_NAME)
        except BiometricStoreError as exc:
            logger.warning("Face recognition disabled: %s", exc)
            return
        if self.face is None:
            det = self.s.model_path(self.s.FACE_DETECTOR_MODEL)
            rec = self.s.model_path(self.s.FACE_RECOGNIZER_MODEL)
            if not det.exists() or not rec.exists():
                logger.warning("Face recognition disabled: model files missing in %s", self.s.MODELS_DIR)
                return
            self.face = FaceAnalyzer(str(det), str(rec), score_threshold=self.s.FACE_DETECTION_SCORE,
                                     min_size=self.s.FACE_MIN_SIZE_PX, min_sharpness=self.s.FACE_MIN_SHARPNESS)
        self.enrollment_sync = EnrollmentSync(self.client, self.store, self.gallery)

    def _make_worker(self, key: str, source: int | str) -> CaptureWorker:
        return CaptureWorker(source, width=self.s.FRAME_WIDTH, height=self.s.FRAME_HEIGHT, fps=self.s.CAPTURE_FPS,
                             opener=self.opener, reconnect_initial=self.s.RECONNECT_INITIAL_SECONDS,
                             reconnect_max=self.s.RECONNECT_MAX_SECONDS, name=_stream_name(key))

    def sink(self, event: EngineEvent, evidence: bytes | None) -> None:
        self.queue.put(event.to_backend(), evidence)

    @property
    def labels(self) -> dict[uuid.UUID, str]:
        return self.enrollment_sync.labels if self.enrollment_sync else {}

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        logger.info("Starting %s v%s (config source: %s, backend: %s)", self.s.ENGINE_NAME, self.s.ENGINE_VERSION,
                    self.s.CONFIG_SOURCE, "configured" if self.client else "NOT configured - events stay local")
        self._init_face()
        _ = self.detector  # load + warm up before cameras start
        if self.delivery:
            self.delivery.start()
        self.sync_enrollments()
        self.sync_config()
        self._stop.clear()
        self._supervisor = threading.Thread(target=self._supervise, name="engine-supervisor", daemon=True)
        self._supervisor.start()

    def stop(self) -> None:
        self._stop.set()
        if self._supervisor:
            self._supervisor.join(5)
        with self._lock:
            for cam_id in list(self.processors):
                self._stop_processor(cam_id)
        self.registry.stop_all()
        if self.delivery:
            self.delivery.process_once()  # last attempt to deliver the final events
            self.delivery.stop()
        self._report_status("STOPPED")
        if self.client:
            self.client.close()
        self.queue.close()

    def _supervise(self) -> None:
        last = {"config": time.time(), "enroll": time.time(), "health": 0.0, "status": 0.0, "purge": 0.0}
        while not self._stop.wait(1.0):
            now = time.time()
            try:
                if now - last["config"] >= self.s.CONFIG_POLL_SECONDS:
                    last["config"] = now
                    self.sync_config()
                if now - last["enroll"] >= self.s.ENROLLMENT_POLL_SECONDS:
                    last["enroll"] = now
                    self.sync_enrollments()
                if now - last["health"] >= self.s.HEALTH_REPORT_SECONDS:
                    last["health"] = now
                    self._report_health()
                if now - last["status"] >= self.s.STATUS_REPORT_SECONDS:
                    last["status"] = now
                    self._report_status()
                if now - last["purge"] >= 3600:
                    last["purge"] = now
                    self.queue.purge_dead(self.s.DEAD_LETTER_RETENTION_DAYS)
            except Exception:
                logger.exception("Supervisor iteration failed")

    # ------------------------------------------------------------------ configuration
    def sync_config(self) -> dict[str, Any]:
        try:
            configs = self.config_provider.fetch()
        except Exception as exc:  # backend down and no cache, or invalid YAML
            self.last_config_error = f"{exc.__class__.__name__}: {exc}"[:300]
            logger.warning("Camera configuration unavailable: %s", self.last_config_error)
            return {"error": self.last_config_error}
        self.last_config_error = None
        self.last_config_sync = time.time()
        wanted = {c.id: c for c in configs}
        started, restarted, stopped = [], [], []
        with self._lock:
            for cam_id in list(self.processors):
                if cam_id not in wanted:
                    self._stop_processor(cam_id)
                    stopped.append(str(cam_id))
            for cam_id, cfg in wanted.items():
                old = self.configs.get(cam_id)
                self.configs[cam_id] = cfg
                if cam_id in self.paused:
                    continue
                if cam_id in self.processors:
                    if old is not None and old.config_version != cfg.config_version:
                        self._stop_processor(cam_id)
                        if self._start_processor(cfg):
                            restarted.append(str(cam_id))
                elif self._start_processor(cfg):
                    started.append(str(cam_id))
            for cam_id in list(self.configs):
                if cam_id not in wanted:
                    del self.configs[cam_id]
        if started or restarted or stopped:
            logger.info("Config sync: started=%d restarted=%d stopped=%d", len(started), len(restarted), len(stopped))
        return {"cameras": len(wanted), "started": started, "restarted": restarted, "stopped": stopped}

    def _start_processor(self, cfg: CameraConfig) -> bool:
        try:
            source = resolve_source(cfg.camera_type, cfg.source_identifier, cfg.stream_url)
        except ValueError as exc:
            self.camera_errors[cfg.id] = str(exc)
            logger.warning("Camera %s not started: %s", cfg.name, exc)
            return False
        key = cfg.source_key
        if any(p.camera.source_key == key for p in self.processors.values()):
            # Two camera records pointing at the same stream would double-count every event.
            self.camera_errors[cfg.id] = "another camera already uses this stream"
            logger.warning("Camera %s not started: duplicate stream", cfg.name)
            return False
        capture = self.registry.acquire(key, source)
        proc = CameraProcessor(cfg, capture, self.detector, self.s, self.sink, face_analyzer=self.face,
                               gallery=self.gallery, labels=self.labels, annotate=self.s.PREVIEW_ENABLED)
        proc.start()
        self.processors[cfg.id] = proc
        self.camera_errors.pop(cfg.id, None)
        logger.info("Camera %s started (%d zones, %d lines)", cfg.name, len(cfg.zone_regions),
                    len(cfg.crossing_lines))
        return True

    def _stop_processor(self, cam_id: uuid.UUID) -> None:
        proc = self.processors.pop(cam_id, None)
        if proc is None:
            return
        proc.stop()
        self.registry.release(proc.camera.source_key)
        logger.info("Camera %s stopped", proc.camera.name)

    def start_camera(self, cam_id: uuid.UUID) -> bool:
        with self._lock:
            cfg = self.configs.get(cam_id)
            if cfg is None:
                raise KeyError(cam_id)
            self.paused.discard(cam_id)
            if cam_id in self.processors:
                return True
            return self._start_processor(cfg)

    def stop_camera(self, cam_id: uuid.UUID) -> None:
        with self._lock:
            if cam_id not in self.configs:
                raise KeyError(cam_id)
            self.paused.add(cam_id)
            self._stop_processor(cam_id)

    # ------------------------------------------------------------------ enrolment
    def sync_enrollments(self) -> dict:
        if self.enrollment_sync is None:
            return {"enabled": False}
        result = self.enrollment_sync.sync()
        for proc in self.processors.values():
            proc.labels = self.labels
        return result

    def pending_enrollments(self) -> list[dict]:
        if self.enrollment_sync is None:
            return []
        return [{"profile_id": p["profile_id"], "employee_id": p["employee_id"],
                 "employee_code": p.get("employee_code")} for p in self.enrollment_sync.pending]

    def enroll(self, profile_id: uuid.UUID, images: list[np.ndarray], employee_id: uuid.UUID | None = None,
               report: bool = True) -> EnrollmentOutcome:
        if self.face is None or self.store is None or self.enrollment_sync is None:
            raise RuntimeError("face recognition is not available (models or DATA_ENCRYPTION_KEY missing)")
        if employee_id is None:
            match = next((p for p in self.enrollment_sync.pending if p["profile_id"] == str(profile_id)), None)
            if match is None:
                self.enrollment_sync.sync()
                match = next((p for p in self.enrollment_sync.pending if p["profile_id"] == str(profile_id)), None)
            if match is None:
                raise LookupError("profile is not pending enrolment (consent missing, revoked or already enrolled)")
            employee_id = uuid.UUID(match["employee_id"])
        with self._enroll_lock:
            outcome = enroll(self.face, self.store, self.gallery, profile_id=profile_id, employee_id=employee_id,
                             images=images, min_samples=self.s.ENROLLMENT_MIN_SAMPLES,
                             duplicate_threshold=self.s.FACE_ACCEPT_SIMILARITY)
        if report and self.client is not None:
            try:
                self.client.enrollment_result(profile_id, outcome.backend_payload())
            except BackendError as exc:
                if outcome.success:  # the backend would never activate it: do not keep an orphan template
                    self.store.delete(profile_id)
                raise RuntimeError(f"backend did not accept the enrolment result: {exc}") from exc
        if outcome.success:
            if self.client is not None:
                self.sync_enrollments()
            else:
                self.enrollment_sync.sync()
        return outcome

    # ------------------------------------------------------------------ reporting
    def _report_health(self) -> None:
        if self.client is None:
            return
        for cam_id, proc in list(self.processors.items()):
            try:
                self.client.camera_health(cam_id, proc.health())
            except BackendError as exc:
                logger.debug("Health report failed for %s: %s", proc.camera.name, exc)

    def status(self) -> dict[str, Any]:
        procs = list(self.processors.values())
        infer = [p.stats["inference_ms"] for p in procs if p.stats["frames_processed"]]
        degraded = any(p.health()["status"] != "ONLINE" for p in procs)
        return {
            "engine": self.s.ENGINE_NAME,
            "version": self.s.ENGINE_VERSION,
            "state": "DEGRADED" if degraded or self.last_config_error else "RUNNING",
            "uptime_seconds": round(time.time() - self.started_at),
            "backend_configured": self.client is not None,
            "backend_online": self.delivery.online if self.delivery else None,
            "config_source": self.s.CONFIG_SOURCE if self.client else "file",
            "last_config_sync": self.last_config_sync,
            "last_config_error": self.last_config_error,
            "inference_device": getattr(self._detector, "device", None),
            "detector": getattr(self._detector, "name", None),
            "face_recognition": self.face is not None and self.store is not None,
            "enrolled_employees": len(self.gallery),
            "cameras_configured": len(self.configs),
            "cameras_running": len(procs),
            "avg_inference_ms": round(float(np.mean(infer)), 1) if infer else None,
            "cpu_percent": psutil.cpu_percent(interval=None),
            "memory_mb": round(psutil.Process().memory_info().rss / 1e6, 1),
            "queue": self.queue.stats(),
            "delivery": self.delivery.snapshot() if self.delivery else None,
        }

    def _report_status(self, state: str | None = None) -> None:
        if self.client is None:
            return
        st = self.status()
        payload = {
            "engine_version": self.s.ENGINE_VERSION,
            "state": state or st["state"],
            "active_cameras": [str(c) for c in self.processors],
            "queue_depth": st["queue"]["pending"],
            "avg_inference_ms": st["avg_inference_ms"],
            "models": {"detector": str(st["detector"]), "face": f"{MODEL_NAME}-{MODEL_VERSION}"
                       if st["face_recognition"] else "disabled"},
            "extra": {"cpu_percent": st["cpu_percent"], "memory_mb": st["memory_mb"],
                      "enrolled_employees": st["enrolled_employees"], "device": st["inference_device"]},
        }
        try:
            self.client.report_status(payload)
        except BackendError as exc:
            logger.debug("Status report failed: %s", exc)

    def cameras(self) -> list[dict[str, Any]]:
        out = []
        for cam_id, cfg in self.configs.items():
            proc = self.processors.get(cam_id)
            out.append({
                "id": str(cam_id), "name": cfg.name, "camera_type": cfg.camera_type,
                "config_version": cfg.config_version, "zones": len(cfg.zone_regions),
                "lines": len(cfg.crossing_lines), "running": proc is not None, "paused": cam_id in self.paused,
                "error": self.camera_errors.get(cam_id),
                "health": proc.health() if proc else None,
                "stats": dict(proc.stats) if proc else None,
                "capture": proc.capture.snapshot() if proc and proc.capture else None,
            })
        return out

    def recent_events(self, limit: int = 50) -> list[dict]:
        events = [e for p in self.processors.values() for e in p.emitter.log]
        events.sort(key=lambda e: e.timestamp, reverse=True)
        return [e.to_backend() for e in events[:limit]]

    def preview_jpeg(self, cam_id: uuid.UUID, quality: int = 75) -> bytes | None:
        proc = self.processors.get(cam_id)
        if proc is None:
            raise KeyError(cam_id)
        img = proc.latest_annotated()
        if img is None:
            return None
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
        return buf.tobytes() if ok else None

    def send_test_event(self, cam_id: uuid.UUID, event_type: EventType = EventType.PERSON_DETECTED) -> dict:
        cfg = self.configs.get(cam_id)
        if cfg is None:
            raise KeyError(cam_id)
        event = EngineEvent(camera_id=cam_id, event_type=event_type,
                            timestamp=datetime.now(UTC),
                            tracking_id="test", zone_id=cfg.zone_id, confidence=0.99, review_status="PENDING_REVIEW",
                            metadata={"test_event": True, "source": "control_api"})
        self.sink(event, None)
        return event.to_backend()
