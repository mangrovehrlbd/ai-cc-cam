"""Alert creation (deduplicated), review and querying.

Alerts are *indicators for human review*. Nothing in this module labels an employee
as violating a policy; reviewers decide via ACKNOWLEDGED / RESOLVED / DISMISSED.
"""

import uuid
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError
from app.models import Alert
from app.models.enums import AlertSeverity, AlertStatus, AlertType
from app.repositories.repositories import AlertRepository
from app.schemas.alert import AlertOut, AlertReview
from app.services import audit_service, realtime
from app.services.context import RequestContext
from app.utils.time import utcnow


def raise_alert(
    db: Session,
    *,
    alert_type: AlertType,
    severity: AlertSeverity,
    title: str,
    message: str,
    employee_id: uuid.UUID | None = None,
    camera_id: uuid.UUID | None = None,
    zone_id: uuid.UUID | None = None,
    detection_event_id: uuid.UUID | None = None,
    movement_session_id: uuid.UUID | None = None,
    submission_id: uuid.UUID | None = None,
    dedupe_key: str | None = None,
    details: dict[str, Any] | None = None,
    commit: bool = False,
) -> Alert | None:
    """Create an alert unless one with the same dedupe key already exists."""
    repo = AlertRepository(db)
    if dedupe_key and repo.by_dedupe_key(dedupe_key) is not None:
        return None
    alert = Alert(
        alert_type=alert_type,
        severity=severity,
        status=AlertStatus.OPEN,
        title=title[:200],
        message=message,
        triggered_at=utcnow(),
        employee_id=employee_id,
        camera_id=camera_id,
        zone_id=zone_id,
        detection_event_id=detection_event_id,
        movement_session_id=movement_session_id,
        submission_id=submission_id,
        dedupe_key=dedupe_key,
        details={"requires_human_review": True, **(details or {})},
    )
    repo.add(alert)
    realtime.queue(db, realtime.ALERT_CREATED, lambda: AlertOut.model_validate(alert).model_dump())
    if commit:
        db.commit()
    return alert


def review_alert(db: Session, ctx: RequestContext, alert_id: uuid.UUID, data: AlertReview) -> Alert:
    alert = AlertRepository(db).get_or_404(alert_id)
    if alert.status in (AlertStatus.RESOLVED, AlertStatus.DISMISSED) and data.status == AlertStatus.ACKNOWLEDGED:
        raise ConflictError("Alert is already closed")
    before = alert.status
    alert.status = data.status
    alert.reviewed_by_id = ctx.user_id
    alert.reviewed_at = utcnow()
    alert.review_note = data.note
    audit_service.record(db, ctx, "alert.review", "alert", alert.id,
                         {"from": before, "to": data.status, "type": alert.alert_type})
    realtime.queue(db, realtime.ALERT_UPDATED, lambda: AlertOut.model_validate(alert).model_dump())
    db.commit()
    return alert


def query(
    *,
    status: list[AlertStatus] | None = None,
    alert_type: AlertType | None = None,
    severity: AlertSeverity | None = None,
    employee_id: uuid.UUID | None = None,
    camera_id: uuid.UUID | None = None,
    start=None,
    end=None,
) -> Select:
    stmt = select(Alert)
    if status:
        stmt = stmt.where(Alert.status.in_(status))
    if alert_type:
        stmt = stmt.where(Alert.alert_type == alert_type)
    if severity:
        stmt = stmt.where(Alert.severity == severity)
    if employee_id:
        stmt = stmt.where(Alert.employee_id == employee_id)
    if camera_id:
        stmt = stmt.where(Alert.camera_id == camera_id)
    if start:
        stmt = stmt.where(Alert.triggered_at >= start)
    if end:
        stmt = stmt.where(Alert.triggered_at < end)
    return stmt.order_by(Alert.triggered_at.desc())
