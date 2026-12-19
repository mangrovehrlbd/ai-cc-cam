"""AI detection-event ingestion and human review."""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, ValidationFailed
from app.models import Camera, CorrectionRecord, DetectionEvent, Employee, Zone
from app.models.enums import (
    AlertSeverity,
    AlertType,
    EmployeeStatus,
    EventType,
    ReviewStatus,
)
from app.repositories.repositories import EmployeeRepository, EventRepository
from app.schemas.event import DetectionEventIn, DetectionEventOut, EventReviewRequest, IngestItemResult
from app.services import alert_service, audit_service, camera_service, movement_service, realtime
from app.services import settings_service as settings_svc
from app.services.context import RequestContext
from app.services.employee_service import has_enrolled_profile
from app.services.settings_service import Thresholds
from app.utils.time import utcnow

logger = logging.getLogger(__name__)

# Events that never carry identity.
NON_IDENTITY_EVENTS = {EventType.UNKNOWN_PERSON, EventType.CAMERA_DISCONNECTED}
# Events that are anonymous-by-nature when unattributed (no review needed).
ANONYMOUS_OK_EVENTS = {EventType.PERSON_DETECTED, EventType.MOVEMENT_DETECTED,
                       EventType.POSSIBLE_PHONE_ACTIVITY}
NON_REVIEWABLE = {EventType.CAMERA_DISCONNECTED}


def _decide_identity(
    db: Session, data: DetectionEventIn, employee: Employee | None, th: Thresholds
) -> tuple[uuid.UUID | None, ReviewStatus, str | None]:
    """Return (effective employee_id, review_status, reason)."""
    if data.event_type in NON_IDENTITY_EVENTS:
        return None, ReviewStatus.NOT_REQUIRED, None
    if data.review_status == "PENDING_REVIEW":
        return None, ReviewStatus.PENDING_REVIEW, "flagged as uncertain by the AI engine"
    if employee is None:
        if data.event_type in ANONYMOUS_OK_EVENTS:
            return None, ReviewStatus.NOT_REQUIRED, None
        return None, ReviewStatus.PENDING_REVIEW, "no identity supplied"
    identity_conf = data.identity_confidence if data.identity_confidence is not None else data.confidence
    if employee.status != EmployeeStatus.ACTIVE:
        return None, ReviewStatus.PENDING_REVIEW, "suggested employee is inactive"
    if identity_conf < th.face_match_min_confidence:
        return None, ReviewStatus.PENDING_REVIEW, "identity confidence below threshold"
    if not has_enrolled_profile(db, employee.id):
        return None, ReviewStatus.PENDING_REVIEW, "employee has no enrolled face profile"
    return employee.id, ReviewStatus.AUTO_ACCEPTED, None


def ingest_one(db: Session, ctx: RequestContext, data: DetectionEventIn, th: Thresholds) -> IngestItemResult:
    repo = EventRepository(db)
    existing = repo.by_external_id(data.event_id)
    if existing is not None:
        return IngestItemResult(event_id=data.event_id, status="duplicate", id=existing.id,
                                review_status=existing.review_status)

    camera = db.get(Camera, data.camera_id)
    if camera is None:
        return IngestItemResult(event_id=data.event_id, status="rejected", error="unknown camera_id")
    if not camera.is_enabled and data.event_type != EventType.CAMERA_DISCONNECTED:
        return IngestItemResult(event_id=data.event_id, status="rejected", error="camera is disabled")

    zone_id = data.zone_id or camera.zone_id
    if data.zone_id is not None and db.get(Zone, data.zone_id) is None:
        return IngestItemResult(event_id=data.event_id, status="rejected", error="unknown zone_id")
    if data.event_type in (EventType.ZONE_ENTERED, EventType.ZONE_EXITED) and zone_id is None:
        return IngestItemResult(event_id=data.event_id, status="rejected",
                                error="zone events require a zone (event or camera zone)")

    metadata = dict(data.metadata)
    employee = None
    if data.employee_id is not None:
        employee = db.get(Employee, data.employee_id)
        if employee is None:
            metadata["unresolved_employee_ref"] = str(data.employee_id)

    effective_employee_id, review_status, reason = _decide_identity(db, data, employee, th)
    if reason:
        metadata["review_reason"] = reason

    event = DetectionEvent(
        external_event_id=data.event_id,
        camera_id=camera.id,
        event_type=data.event_type,
        occurred_at=data.timestamp,
        received_at=utcnow(),
        zone_id=zone_id,
        confidence=data.confidence,
        identity_confidence=data.identity_confidence,
        tracking_id=data.tracking_id,
        evidence_ref=data.evidence_ref,
        event_metadata=metadata,
        reported_employee_id=employee.id if employee else None,
        employee_id=effective_employee_id,
        review_status=review_status,
    )
    try:
        repo.add(event)
    except IntegrityError:
        db.rollback()
        dup = repo.by_external_id(data.event_id)
        return IngestItemResult(event_id=data.event_id, status="duplicate", id=dup.id if dup else None)

    _side_effects(db, event, camera, th)
    movement_service.process_event(db, event, th)
    realtime.queue(db, realtime.EVENT_CREATED, lambda: DetectionEventOut.from_model(event).model_dump())
    db.commit()
    return IngestItemResult(event_id=data.event_id, status="created", id=event.id,
                            review_status=event.review_status)


def _side_effects(db: Session, event: DetectionEvent, camera: Camera, th: Thresholds) -> None:
    if event.event_type == EventType.CAMERA_DISCONNECTED:
        if camera_service.mark_disconnected(
            db, camera, str(event.event_metadata.get("message") or "Reported disconnected by AI engine")
        ):
            camera_service.queue_camera_status(db, camera)
    elif event.event_type == EventType.UNKNOWN_PERSON and event.confidence >= th.unknown_person_min_confidence:
        # One alert per camera-local track; tracking IDs are never linked across cameras.
        key_part = f"{camera.id}:{event.tracking_id}" if event.tracking_id else str(event.id)
        alert_service.raise_alert(
            db,
            alert_type=AlertType.UNKNOWN_PERSON,
            severity=AlertSeverity.HIGH,
            title=f"Unknown person detected at '{camera.name}'",
            message="A person who could not be matched to an enrolled employee was detected. Please review.",
            camera_id=camera.id,
            zone_id=event.zone_id,
            detection_event_id=event.id,
            dedupe_key=f"UNKNOWN_PERSON:{key_part}",
            details={"confidence": event.confidence, "tracking_id": event.tracking_id},
        )
    elif (
        event.event_type == EventType.POSSIBLE_PHONE_ACTIVITY
        and th.phone_activity_alerts_enabled
        and event.employee_id is not None
        and event.confidence >= th.phone_activity_min_confidence
    ):
        hour = event.occurred_at.strftime("%Y%m%d%H")
        alert_service.raise_alert(
            db,
            alert_type=AlertType.POSSIBLE_PHONE_ACTIVITY,
            severity=AlertSeverity.LOW,
            title="Possible phone activity (AI indicator)",
            message="The AI engine reported possible phone activity. This is an unverified indicator.",
            employee_id=event.employee_id,
            camera_id=camera.id,
            zone_id=event.zone_id,
            detection_event_id=event.id,
            dedupe_key=f"PHONE:{event.employee_id}:{hour}",
            details={"confidence": event.confidence},
        )


def ingest_batch(db: Session, ctx: RequestContext, items: list[DetectionEventIn]) -> list[IngestItemResult]:
    th = settings_svc.load(db)
    results: list[IngestItemResult] = []
    # Process in chronological order so sessions build incrementally.
    for data in sorted(items, key=lambda d: d.timestamp):
        try:
            results.append(ingest_one(db, ctx, data, th))
        except Exception as exc:  # isolate failures per event
            db.rollback()
            logger.exception("Failed to ingest event %s", data.event_id)
            results.append(IngestItemResult(event_id=data.event_id, status="rejected",
                                            error=f"processing error: {exc.__class__.__name__}"))
    return results


# ---------------------------------------------------------------- review


def review_event(db: Session, ctx: RequestContext, event_id: uuid.UUID, data: EventReviewRequest) -> DetectionEvent:
    event = EventRepository(db).get_or_404(event_id)
    if event.event_type in NON_REVIEWABLE:
        raise ValidationFailed("This event type does not carry identity and cannot be reviewed")

    before = {
        "review_status": str(event.review_status),
        "employee_id": str(event.employee_id) if event.employee_id else None,
    }
    old_employee_id = event.employee_id
    old_reliable = movement_service.is_reliable(event)

    if data.decision == ReviewStatus.VERIFIED:
        employee_id = data.employee_id or event.reported_employee_id
        if employee_id is None and event.event_type not in (EventType.PERSON_DETECTED,
                                                             EventType.MOVEMENT_DETECTED):
            raise ValidationFailed("employee_id is required to verify this event")
        if employee_id is not None:
            employee = EmployeeRepository(db).get_or_404(employee_id)
            if employee.status != EmployeeStatus.ACTIVE:
                raise ValidationFailed("Cannot attribute an event to an inactive employee")
        event.employee_id = employee_id
        event.review_status = ReviewStatus.VERIFIED
    else:
        event.employee_id = None
        event.review_status = ReviewStatus.REJECTED

    if before == {"review_status": str(event.review_status),
                  "employee_id": str(event.employee_id) if event.employee_id else None}:
        raise ConflictError("Event already has this review outcome")

    event.reviewed_by_id = ctx.user_id
    event.reviewed_at = utcnow()
    event.review_note = data.note
    db.add(CorrectionRecord(
        entity_type="detection_event", entity_id=event.id, action=f"REVIEW_{data.decision}",
        before=before,
        after={"review_status": str(event.review_status),
               "employee_id": str(event.employee_id) if event.employee_id else None},
        reason=data.note, corrected_by_id=ctx.user_id,
    ))
    audit_service.record(db, ctx, "event.review", "detection_event", event.id,
                         {"decision": data.decision, "employee_id": event.employee_id})
    db.flush()

    # Re-derive movement state for every employee affected by the change.
    th = settings_svc.load(db)
    affected = {e for e in (old_employee_id if old_reliable else None,
                            event.employee_id if movement_service.is_reliable(event) else None) if e}
    if event.event_type in movement_service.MOVEMENT_EVENTS:
        for emp_id in affected:
            movement_service.replay_employee(db, emp_id, event.occurred_at, th)
            if event.event_type in movement_service.BOUNDARY_EVENTS:
                from app.services import submission_service

                submission_service.refresh_for_employee(db, emp_id, event.occurred_at)
    elif movement_service.is_reliable(event):
        event.processed_at = utcnow()

    event = EventRepository(db).get_or_404(event_id)
    realtime.queue(db, realtime.EVENT_REVIEWED, lambda: DetectionEventOut.from_model(event).model_dump())
    db.commit()
    return event


def corrections_for(db: Session, entity_type: str, entity_id: uuid.UUID) -> list[CorrectionRecord]:
    return list(
        db.scalars(
            select(CorrectionRecord)
            .where(CorrectionRecord.entity_type == entity_type, CorrectionRecord.entity_id == entity_id)
            .order_by(CorrectionRecord.created_at)
        )
    )
