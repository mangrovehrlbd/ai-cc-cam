"""Aggregated, database-driven dashboard metrics. No counts are hard-coded."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Alert, Camera, DetectionEvent, Employee, MovementSession
from app.models.enums import (
    AlertStatus,
    EmployeeStatus,
    EventType,
    PresenceStatus,
    ReviewStatus,
    SessionStatus,
    SessionType,
)
from app.services.movement_service import RELIABLE
from app.utils.time import day_bounds, local_today, utcnow


def summary(db: Session) -> dict:
    today = local_today()
    start, end = day_bounds(today)

    total = db.scalar(select(func.count()).select_from(Employee)) or 0
    active = db.scalar(
        select(func.count()).select_from(Employee).where(Employee.status == EmployeeStatus.ACTIVE)
    ) or 0
    inside = db.scalar(
        select(func.count()).select_from(Employee).where(
            Employee.status == EmployeeStatus.ACTIVE,
            Employee.presence_status == PresenceStatus.INSIDE,
            Employee.presence_updated_at >= start,
        )
    ) or 0
    # Outside = left the premises today and not yet returned.
    outside = db.scalar(
        select(func.count(func.distinct(MovementSession.employee_id)))
        .join(Employee, Employee.id == MovementSession.employee_id)
        .where(
            Employee.status == EmployeeStatus.ACTIVE,
            MovementSession.session_type == SessionType.OUTSIDE,
            MovementSession.status == SessionStatus.OPEN,
            MovementSession.started_at >= start,
        )
    ) or 0

    def _count_events(*conds) -> int:
        return db.scalar(
            select(func.count()).select_from(DetectionEvent).where(
                DetectionEvent.occurred_at >= start, DetectionEvent.occurred_at < end, *conds
            )
        ) or 0

    entries = _count_events(DetectionEvent.event_type == EventType.ENTRY_DETECTED,
                            DetectionEvent.review_status.in_(RELIABLE))
    exits = _count_events(DetectionEvent.event_type == EventType.EXIT_DETECTED,
                          DetectionEvent.review_status.in_(RELIABLE))
    pending_review = _count_events(DetectionEvent.review_status == ReviewStatus.PENDING_REVIEW)
    unknown = _count_events(DetectionEvent.event_type == EventType.UNKNOWN_PERSON)

    alert_rows = db.execute(
        select(Alert.severity, func.count())
        .where(Alert.status.in_([AlertStatus.OPEN, AlertStatus.ACKNOWLEDGED]))
        .group_by(Alert.severity)
    ).all()
    alerts_by_severity = {str(s): n for s, n in alert_rows}

    cam_rows = db.execute(
        select(Camera.connection_status, func.count()).where(Camera.is_enabled.is_(True))
        .group_by(Camera.connection_status)
    ).all()
    cameras_total = db.scalar(select(func.count()).select_from(Camera)) or 0
    cameras_by_status = {str(s): n for s, n in cam_rows}

    return {
        "date": today.isoformat(),
        "generated_at": utcnow(),
        "employees": {
            "total_registered": total,
            "active": active,
            "currently_inside": inside,
            "currently_outside": outside,
            "unknown_or_not_arrived": max(active - inside - outside, 0),
        },
        "today": {
            "entries": entries,
            "exits": exits,
            "pending_review_events": pending_review,
            "unknown_person_detections": unknown,
        },
        "alerts": {
            "active_total": sum(alerts_by_severity.values()),
            "by_severity": alerts_by_severity,
        },
        "cameras": {
            "total": cameras_total,
            "enabled": sum(cameras_by_status.values()),
            "by_status": cameras_by_status,
        },
    }


def recent_events(db: Session, limit: int = 20) -> list[DetectionEvent]:
    return list(
        db.scalars(
            select(DetectionEvent).order_by(DetectionEvent.occurred_at.desc()).limit(limit)
        ).unique()
    )


def camera_status(db: Session) -> list[Camera]:
    return list(db.scalars(select(Camera).order_by(Camera.name)).unique())


def presence_board(db: Session, status: PresenceStatus | None = None) -> list[Employee]:
    stmt = select(Employee).where(Employee.status == EmployeeStatus.ACTIVE)
    if status:
        stmt = stmt.where(Employee.presence_status == status)
    return list(db.scalars(stmt.order_by(Employee.full_name)).unique())
