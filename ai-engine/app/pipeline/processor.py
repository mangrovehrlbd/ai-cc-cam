"""Per-camera processing pipeline: detect → track → identify → zones / lines / activity → events.

Capture, inference and event delivery run on separate threads. The processor pulls the
latest frame at TARGET_FPS; frames that arrive faster than the CPU can process are dropped
(never queued), so latency stays bounded on a laptop CPU.
"""

import logging
import threading
import time
import uuid
from collections import deque

import numpy as np

from app.activity_detection.activity import MovementAnalyzer, PhoneActivityAnalyzer
from app.camera.capture import CaptureWorker
from app.core.config import Settings
from app.detection.detector import Detector
from app.event_processing.events import EmitterConfig, EventEmitter, EventSink
from app.recognition.face import FaceAnalyzer
from app.recognition.identity import Gallery, IdentityResolver, IdentityThresholds
from app.schemas.models import CameraConfig, EventType
from app.tracking.tracker import ByteTrackTracker, TrackRegistry, TrackState
from app.zone_monitoring.lines import LineCrossingDetector
from app.zone_monitoring.zones import ZoneMonitor

logger = logging.getLogger(__name__)


class CameraProcessor:
    def __init__(
        self,
        camera: CameraConfig,
        capture: CaptureWorker | None,
        detector: Detector,
        settings: Settings,
        sink: EventSink,
        *,
        face_analyzer: FaceAnalyzer | None = None,
        gallery: Gallery | None = None,
        labels: dict[uuid.UUID, str] | None = None,
        annotate: bool = False,
        tracker=None,
    ):
        self.camera = camera
        self.capture = capture
        self.detector = detector
        self.s = settings
        self.face = face_analyzer
        self.gallery = gallery or Gallery()
        self.labels = labels if labels is not None else {}
        self.annotate = annotate
        pc = camera.processing_config or {}
        self.target_fps = float(pc.get("fps") or settings.TARGET_FPS)
        self.tracker = tracker or ByteTrackTracker(
            frame_rate=self.target_fps, high_thresh=settings.TRACK_HIGH_THRESH, low_thresh=settings.TRACK_LOW_THRESH,
            new_track_thresh=settings.TRACK_NEW_THRESH, match_thresh=settings.TRACK_MATCH_THRESH,
            buffer_seconds=settings.TRACK_BUFFER_SECONDS)
        self.registry = TrackRegistry(str(camera.id)[:8], expire_seconds=settings.TRACK_EXPIRE_SECONDS,
                                      min_hits=settings.TRACK_MIN_HITS)
        self.zones = ZoneMonitor(camera.zone_regions, enter_seconds=settings.ZONE_ENTER_SECONDS,
                                 exit_seconds=settings.ZONE_EXIT_SECONDS)
        self.lines = LineCrossingDetector(camera.crossing_lines, confirm_seconds=settings.LINE_CONFIRM_SECONDS,
                                          min_travel=settings.LINE_MIN_TRAVEL,
                                          cooldown_seconds=settings.LINE_COOLDOWN_SECONDS)
        self.activities = [
            MovementAnalyzer(movement_enabled=settings.MOVEMENT_EVENTS_ENABLED,
                             min_displacement=settings.MOVEMENT_MIN_DISPLACEMENT,
                             interval_seconds=settings.MOVEMENT_INTERVAL_SECONDS,
                             rapid_enabled=settings.RAPID_MOVEMENT_ENABLED, rapid_speed=settings.RAPID_MOVEMENT_SPEED,
                             rapid_min_seconds=settings.RAPID_MOVEMENT_MIN_SECONDS),
            PhoneActivityAnalyzer(enabled=settings.PHONE_DETECTION_ENABLED, min_seconds=settings.PHONE_MIN_SECONDS),
        ]
        self.identity_th = IdentityThresholds(
            accept=settings.FACE_ACCEPT_SIMILARITY, suggest=settings.FACE_SUGGEST_SIMILARITY,
            margin=settings.FACE_MIN_MARGIN, min_votes=settings.FACE_MIN_VOTES,
            unknown_min_faces=settings.UNKNOWN_MIN_FACES)
        self.emitter = EventEmitter(camera, sink, EmitterConfig(
            identity_wait_seconds=settings.IDENTITY_WAIT_SECONDS, dedupe_seconds=settings.EVENT_DEDUPE_SECONDS,
            evidence_enabled=settings.EVIDENCE_ENABLED, jpeg_quality=settings.EVIDENCE_JPEG_QUALITY))

        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._latest_annotated: np.ndarray | None = None
        self._disconnect_reported = False
        self.last_ts = 0.0
        self._proc_times: deque = deque(maxlen=30)
        self._infer_ms: deque = deque(maxlen=30)
        self.stats = {"processed_fps": 0.0, "inference_ms": 0.0, "frames_processed": 0, "frames_dropped": 0,
                      "active_tracks": 0, "last_processed_at": None}

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"proc-{self.camera.name}", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)
        self.finish()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def finish(self) -> None:
        """Close all open tracks (zone exits / pending crossings) and flush pending events."""
        for st in self.registry.flush():
            self._handle_lost(st, None)
        self.emitter.flush(force=True)

    # ------------------------------------------------------------------ main loop
    def _run(self) -> None:
        last_seq = 0
        min_interval = 1.0 / self.target_fps
        while not self._stop.is_set():
            self._check_connection()
            frame = self.capture.latest(newer_than=last_seq, timeout=0.5) if self.capture else None
            if frame is None:
                self.emitter.flush()
                continue
            if last_seq and frame.seq > last_seq + 1:
                self.stats["frames_dropped"] += frame.seq - last_seq - 1
            last_seq = frame.seq
            if frame.timestamp - self.last_ts < min_interval:
                self.stats["frames_dropped"] += 1
                continue
            try:
                self.process_frame(frame.image, frame.timestamp)
            except Exception:
                logger.exception("[%s] frame processing failed", self.camera.name)
                self._stop.wait(0.5)

    def _check_connection(self) -> None:
        if self.capture is None:
            return
        st = self.capture.stats
        if st.connected:
            self._disconnect_reported = False
            return
        since = st.disconnected_since
        if (since and not self._disconnect_reported
                and time.time() - since >= self.s.DISCONNECT_EVENT_AFTER_SECONDS):
            self._disconnect_reported = True
            self.emitter.emit_simple(EventType.CAMERA_DISCONNECTED, None, since, 1.0,
                                     {"message": st.last_error or "stream unavailable", "reconnects": st.reconnects})

    # ------------------------------------------------------------------ per-frame processing
    def process_frame(self, image: np.ndarray, ts: float) -> np.ndarray | None:
        t0 = time.perf_counter()
        h, w = image.shape[:2]
        det = self.detector.detect(image)
        boxes = self.tracker.update(det.persons, (h, w))
        active, confirmed_now, expired = self.registry.update(boxes, ts, w, h)
        self.last_ts = ts
        context = {"phones": det.phones, "frame": image}

        for st in confirmed_now:
            if self.s.EMIT_PERSON_DETECTED:
                self.emitter.emit_simple(EventType.PERSON_DETECTED, st, st.first_seen, st.confidence,
                                         {"source": "person_detector"})
        for st in active:
            self._identify(st, image, ts)
            for tr in self.zones.update(st, ts):
                self._zone_event(st, tr, image)
            for cr in self.lines.update(st, ts):
                self._line_event(cr, image)
            for analyzer in self.activities:
                for sig in analyzer.update(st, ts, context):
                    self._activity_event(sig)
        lost_ids = set()
        for st in expired:
            lost_ids.add(st.track_id)
            self._handle_lost(st, image)
        self.emitter.flush(lost_ids)

        # stats
        elapsed = time.perf_counter() - t0
        self._infer_ms.append(det.inference_ms)
        self._proc_times.append(ts)
        span = self._proc_times[-1] - self._proc_times[0] if len(self._proc_times) > 1 else 0
        self.stats.update(
            processed_fps=round((len(self._proc_times) - 1) / span, 1) if span > 0 else 0.0,
            inference_ms=round(float(np.mean(self._infer_ms)), 1), frames_processed=self.stats["frames_processed"] + 1,
            active_tracks=len(active), last_processed_at=ts, pipeline_ms=round(elapsed * 1000, 1))
        if self.annotate:
            from app.pipeline.annotate import draw_overlay

            annotated = draw_overlay(image, self)
            with self._lock:
                self._latest_annotated = annotated
            return annotated
        return None

    def latest_annotated(self) -> np.ndarray | None:
        with self._lock:
            return None if self._latest_annotated is None else self._latest_annotated.copy()

    # ------------------------------------------------------------------ identity
    def _identify(self, st: TrackState, image: np.ndarray, ts: float) -> None:
        if self.face is None or not self.s.FACE_RECOGNITION_ENABLED:
            return
        resolver: IdentityResolver = st.data.setdefault("identity", IdentityResolver(self.identity_th))
        decision = resolver.decision()
        interval = self.s.FACE_RECHECK_SECONDS if decision.status == "CONFIRMED" else self.s.FACE_INTERVAL_SECONDS
        if ts - resolver.last_check < interval:
            return
        resolver.last_check = ts
        obs = self.face.analyze_person(image, st.box)
        if obs is None:
            return
        st.data["last_face_box"] = obs.box
        has_gallery = len(self.gallery) > 0
        resolver.observe(self.gallery.match(obs.embedding) if has_gallery else None)
        after = resolver.decision()
        if after.status == "CONFIRMED" and not st.data.get("face_event"):
            st.data["face_event"] = True
            self.emitter.emit_simple(EventType.FACE_RECOGNIZED, st, ts, st.confidence,
                                     {"votes": resolver.votes[after.employee_id], "faces_seen": resolver.faces_seen},
                                     zone_id=self.camera.zone_id, with_identity=True)
        elif after.status == "UNKNOWN" and has_gallery and not st.data.get("unknown_event"):
            st.data["unknown_event"] = True
            self.emitter.emit_simple(EventType.UNKNOWN_PERSON, st, ts, min(0.99, obs.score),
                                     {"faces_seen": resolver.faces_seen, "gallery_size": len(self.gallery)},
                                     zone_id=self._zone_of(st), evidence=self.emitter.snapshot(image, st.box))

    def _zone_of(self, st: TrackState) -> uuid.UUID | None:
        zones = self.zones.current_zones(st)
        return zones[0] if zones else self.camera.zone_id

    # ------------------------------------------------------------------ event helpers
    def _zone_event(self, st: TrackState, tr, image) -> None:
        etype = EventType.ZONE_ENTERED if tr.kind == "ENTER" else EventType.ZONE_EXITED
        meta = dict(tr.metadata)
        if tr.dwell_seconds is not None:
            meta["dwell_seconds"] = tr.dwell_seconds
        self.emitter.queue_movement(etype, st, tr.at, zone_id=tr.zone_id, subject=f"zone:{tr.zone_id}",
                                    metadata=meta, frame=image)

    def _line_event(self, cr, image) -> None:
        etype = EventType.ENTRY_DETECTED if cr.direction == "ENTRY" else EventType.EXIT_DETECTED
        self.emitter.queue_movement(
            etype, cr.track, cr.at, zone_id=cr.line.zone_id or self.camera.zone_id, subject=f"line:{cr.line.line_id}",
            metadata={**cr.metadata, "direction_certainty": cr.certainty}, force_review=cr.certainty == "LOW",
            frame=image)

    def _activity_event(self, sig) -> None:
        etype = EventType.POSSIBLE_PHONE_ACTIVITY if sig.kind == "POSSIBLE_PHONE_ACTIVITY" else EventType.MOVEMENT_DETECTED
        self.emitter.emit_simple(etype, sig.track, sig.at, sig.confidence, sig.metadata,
                                 zone_id=self._zone_of(sig.track), with_identity=True)

    def _handle_lost(self, st: TrackState, image) -> None:
        for tr in self.zones.track_lost(st):
            self._zone_event(st, tr, None)
        for cr in self.lines.track_lost(st):
            self._line_event(cr, None)

    # ------------------------------------------------------------------ health
    def health(self) -> dict:
        cap = self.capture.snapshot() if self.capture else {"connected": True}
        now = time.time()
        if not cap["connected"]:
            status = "OFFLINE"
        elif self.stats["last_processed_at"] is None or now - self.stats["last_processed_at"] > 10:
            status = "DEGRADED"
        elif self.stats["processed_fps"] and self.stats["processed_fps"] < 0.5 * self.target_fps:
            status = "DEGRADED"
        else:
            status = "ONLINE"
        return {
            "status": status,
            "message": cap.get("last_error"),
            "fps": self.stats["processed_fps"],
            "latency_ms": self.stats["inference_ms"],
            "frames_dropped": self.stats["frames_dropped"],
            "resolution": cap.get("resolution"),
            "extra": {"capture_fps": cap.get("measured_fps"), "active_tracks": self.stats["active_tracks"],
                      "reconnects": cap.get("reconnects"), "pending_events": self.emitter.pending_count},
        }
