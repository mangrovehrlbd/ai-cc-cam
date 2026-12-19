"""Turns analyser output into standardised events.

* Movement events (ENTRY/EXIT/ZONE_*) are held up to IDENTITY_WAIT_SECONDS so face
  recognition can identify the person first. The event keeps its real timestamp.
* Identity comes only from the track's IdentityResolver decision. Candidates/conflicts are
  sent with identity_confidence < 0.80 and review_status=PENDING_REVIEW.
* Line crossings with LOW direction certainty are sent as PENDING_REVIEW.
* Duplicate events (same type / subject / zone or line inside EVENT_DEDUPE_SECONDS) are dropped.
* Evidence snapshots (person crop, JPEG) are attached only when EVIDENCE_ENABLED and the event
  is unknown or needs review — no video is ever stored.
"""

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

import cv2
import numpy as np

from app.recognition.identity import IdentityDecision, IdentityResolver
from app.schemas.models import CameraConfig, EngineEvent, EventType, utc_from_ts
from app.tracking.tracker import TrackState

logger = logging.getLogger(__name__)

EventSink = Callable[[EngineEvent, bytes | None], None]
IDENTITY_EVENTS = {EventType.ENTRY_DETECTED, EventType.EXIT_DETECTED, EventType.ZONE_ENTERED,
                   EventType.ZONE_EXITED}


@dataclass
class _Pending:
    track: TrackState
    event_type: EventType
    at: float
    confidence: float
    zone_id: uuid.UUID | None
    subject_key: str
    metadata: dict
    force_review: bool
    created: float
    evidence: bytes | None = None


@dataclass
class EmitterConfig:
    identity_wait_seconds: float = 3.0
    dedupe_seconds: float = 10.0
    evidence_enabled: bool = False
    jpeg_quality: int = 80


@dataclass
class EventEmitter:
    camera: CameraConfig
    sink: EventSink
    cfg: EmitterConfig = field(default_factory=EmitterConfig)
    clock: Callable[[], float] = time.monotonic
    _pending: list[_Pending] = field(default_factory=list)
    _recent: dict[tuple, float] = field(default_factory=dict)
    emitted: int = 0
    suppressed: int = 0
    log: list[EngineEvent] = field(default_factory=list)  # recent events (for the webcam UI)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def resolver(track: TrackState) -> IdentityResolver | None:
        return track.data.get("identity")

    def _decision(self, track: TrackState) -> IdentityDecision:
        r = self.resolver(track)
        return r.decision() if r else IdentityDecision(None, None, None, "NONE")

    def snapshot(self, frame: np.ndarray | None, box: np.ndarray | None) -> bytes | None:
        if not self.cfg.evidence_enabled or frame is None or box is None:
            return None
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = box
        pad_x, pad_y = 0.1 * (x2 - x1), 0.1 * (y2 - y1)
        crop = frame[int(max(0, y1 - pad_y)):int(min(h, y2 + pad_y)), int(max(0, x1 - pad_x)):int(min(w, x2 + pad_x))]
        if crop.size == 0:
            return None
        ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, self.cfg.jpeg_quality])
        return buf.tobytes() if ok else None

    def _deliver(self, event: EngineEvent, subject_key: str, line_or_zone: str | None,
                 evidence: bytes | None) -> bool:
        key = (event.event_type, str(event.employee_id or subject_key), line_or_zone)
        at = event.timestamp.timestamp()
        last = self._recent.get(key)
        if last is not None and abs(at - last) < self.cfg.dedupe_seconds:
            self.suppressed += 1
            return False
        self._recent[key] = at
        if len(self._recent) > 5000:  # bound memory
            cutoff = at - 10 * self.cfg.dedupe_seconds
            self._recent = {k: v for k, v in self._recent.items() if v >= cutoff}
        needs_evidence = (event.event_type == EventType.UNKNOWN_PERSON or event.review_status == "PENDING_REVIEW"
                          or (event.event_type in IDENTITY_EVENTS and event.employee_id is None))
        self.sink(event, evidence if needs_evidence else None)
        self.emitted += 1
        self.log.append(event)
        del self.log[:-50]
        return True

    # ------------------------------------------------------------------ immediate events
    def emit_simple(self, event_type: EventType, track: TrackState | None, at: float, confidence: float,
                    metadata: dict | None = None, zone_id: uuid.UUID | None = None,
                    with_identity: bool = False, evidence: bytes | None = None,
                    review_hint: str | None = None) -> bool:
        decision = self._decision(track) if (track and with_identity) else IdentityDecision(None, None, None, "NONE")
        event = EngineEvent(
            camera_id=self.camera.id, event_type=event_type, timestamp=utc_from_ts(at),
            employee_id=decision.employee_id, identity_confidence=decision.identity_confidence,
            tracking_id=track.key if track else None, zone_id=zone_id, confidence=max(0.0, min(1.0, confidence)),
            review_status=review_hint or decision.review_hint, metadata=metadata or {},
        )
        return self._deliver(event, track.key if track else self.camera.name, str(zone_id) if zone_id else None,
                             evidence)

    # ------------------------------------------------------------------ identity-dependent events
    def queue_movement(self, event_type: EventType, track: TrackState, at: float, *, zone_id: uuid.UUID | None,
                       subject: str, metadata: dict, force_review: bool = False,
                       frame: np.ndarray | None = None) -> None:
        self._pending.append(_Pending(
            track=track, event_type=event_type, at=at, confidence=track.confidence, zone_id=zone_id,
            subject_key=subject, metadata=metadata, force_review=force_review, created=self.clock(),
            evidence=self.snapshot(frame, track.box),
        ))

    def flush(self, lost_track_ids: set[int] | None = None, force: bool = False) -> int:
        now = self.clock()
        lost_track_ids = lost_track_ids or set()
        remaining, released = [], 0
        for p in self._pending:
            decision = self._decision(p.track)
            ready = (force or decision.status == "CONFIRMED" or p.track.track_id in lost_track_ids
                     or now - p.created >= self.cfg.identity_wait_seconds)
            if not ready:
                remaining.append(p)
                continue
            hint = "PENDING_REVIEW" if (p.force_review or decision.review_hint) else None
            metadata = {**p.metadata, "identity_status": decision.status}
            event = EngineEvent(
                camera_id=self.camera.id, event_type=p.event_type, timestamp=utc_from_ts(p.at),
                employee_id=decision.employee_id,
                identity_confidence=(min(decision.identity_confidence, 0.79)
                                     if (hint and decision.identity_confidence) else decision.identity_confidence),
                tracking_id=p.track.key, zone_id=p.zone_id, confidence=max(0.0, min(1.0, p.confidence)),
                review_status=hint, metadata=metadata,
            )
            if self._deliver(event, p.track.key, p.subject_key, p.evidence):
                released += 1
        self._pending = remaining
        return released

    @property
    def pending_count(self) -> int:
        return len(self._pending)
