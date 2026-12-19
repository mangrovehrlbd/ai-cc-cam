"""Employee outside-movement submissions and their comparison with CCTV sessions."""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.exceptions import PermissionDenied, ValidationFailed
from app.core.permissions import Perm
from app.models import EmployeeMovementSubmission, MovementSession
from app.models.enums import (
    AlertSeverity,
    AlertType,
    EmployeeStatus,
    SessionStatus,
    SessionType,
    SubmissionCategory,
    SubmissionMatchStatus,
    SubmissionStatus,
)
from app.repositories.repositories import EmployeeRepository, SessionRepository, SubmissionRepository
from app.schemas.submission import SubmissionCreate, SubmissionOut, SubmissionReview, SubmissionUpdate
from app.services import alert_service, audit_service, realtime
from app.services import settings_service as settings_svc
from app.services.context import RequestContext
from app.services.settings_service import Thresholds
from app.utils.time import utcnow

INACTIVE_STATUSES = (SubmissionStatus.REJECTED, SubmissionStatus.CANCELLED)
BREAK_CATEGORIES = (SubmissionCategory.PERSONAL_BREAK, SubmissionCategory.PHONE_CALL)


def _minutes(delta: timedelta) -> float:
    return round(delta.total_seconds() / 60, 1)


def compare(db: Session, sub: EmployeeMovementSubmission, th: Thresholds,
            now: datetime | None = None) -> SubmissionMatchStatus:
    """Compare the submission with detected OUTSIDE sessions and store the result."""
    now = now or utcnow()
    tol = timedelta(minutes=th.submission_match_tolerance_minutes)
    previous = sub.match_status
    sub.compared_at = now

    if sub.status in INACTIVE_STATUSES:
        sub.match_status = SubmissionMatchStatus.NOT_APPLICABLE
        sub.matched_session_id = None
        sub.comparison_details = None
        return sub.match_status

    candidates = [
        s for s in SessionRepository(db).overlapping(
            sub.departure_at - tol, sub.expected_return_at + tol,
            session_type=SessionType.OUTSIDE, employee_id=sub.employee_id,
            include_statuses=(SessionStatus.OPEN, SessionStatus.CLOSED, SessionStatus.INCOMPLETE),
        )
        if s.started_at is not None
    ]
    session: MovementSession | None = min(
        candidates, key=lambda s: abs((s.started_at - sub.departure_at).total_seconds()), default=None
    )

    details: dict = {
        "tolerance_minutes": th.submission_match_tolerance_minutes,
        "planned_duration_minutes": _minutes(sub.expected_return_at - sub.departure_at),
        "note": "Comparison is an automated indicator based on CCTV events and requires human review.",
    }
    if session is None:
        sub.matched_session_id = None
        sub.actual_departure_at = None
        sub.actual_return_at = None
        if now < sub.departure_at:
            status = SubmissionMatchStatus.NOT_STARTED
        elif now <= sub.expected_return_at + tol:
            status = SubmissionMatchStatus.AWAITING_EXIT
        else:
            status = SubmissionMatchStatus.NO_EXIT_DETECTED
    else:
        sub.matched_session_id = session.id
        sub.actual_departure_at = session.started_at
        sub.actual_return_at = session.ended_at
        details["departure_deviation_minutes"] = _minutes(session.started_at - sub.departure_at)
        if session.ended_at is not None:
            details["return_deviation_minutes"] = _minutes(session.ended_at - sub.expected_return_at)
            details["actual_duration_minutes"] = _minutes(session.ended_at - session.started_at)
            status = (SubmissionMatchStatus.MATCHED
                      if session.ended_at <= sub.expected_return_at + tol
                      else SubmissionMatchStatus.LATE_RETURN)
        else:
            details["outside_for_minutes"] = _minutes(now - session.started_at)
            status = (SubmissionMatchStatus.OUT_AS_PLANNED
                      if now <= sub.expected_return_at + tol
                      else SubmissionMatchStatus.LATE_RETURN)
        if session.flags:
            details["session_flags"] = list(session.flags)
    sub.match_status = status
    sub.comparison_details = details

    if status == SubmissionMatchStatus.LATE_RETURN and sub.category in BREAK_CATEGORIES:
        alert_service.raise_alert(
            db,
            alert_type=AlertType.POSSIBLE_LATE_BREAK_RETURN,
            severity=AlertSeverity.LOW,
            title="Possible late return from break",
            message="Detected return is later than the expected return time in the employee's "
                    "submission (beyond tolerance). Requires review.",
            employee_id=sub.employee_id,
            submission_id=sub.id,
            movement_session_id=session.id if session else None,
            dedupe_key=f"LATE_BREAK_SUBMISSION:{sub.id}",
            details={k: v for k, v in details.items() if k != "note"},
        )
    if previous != status:
        realtime.queue(db, realtime.SUBMISSION_UPDATED,
                       lambda: SubmissionOut.model_validate(sub).model_dump())
    return status


def refresh_for_employee(db: Session, employee_id: uuid.UUID, around: datetime) -> None:
    """Re-run comparisons for submissions near a movement change (no commit)."""
    th = settings_svc.load(db)
    subs = db.scalars(
        select(EmployeeMovementSubmission).where(
            EmployeeMovementSubmission.employee_id == employee_id,
            EmployeeMovementSubmission.status.not_in(INACTIVE_STATUSES),
            EmployeeMovementSubmission.departure_at >= around - timedelta(hours=24),
            EmployeeMovementSubmission.departure_at <= around + timedelta(hours=24),
        )
    ).unique()
    for sub in subs:
        compare(db, sub, th)


def refresh_open(db: Session, th: Thresholds) -> int:
    """Periodic refresh for submissions whose state depends on the clock."""
    now = utcnow()
    pending_states = (SubmissionMatchStatus.NOT_STARTED, SubmissionMatchStatus.AWAITING_EXIT,
                      SubmissionMatchStatus.OUT_AS_PLANNED)
    subs = list(db.scalars(
        select(EmployeeMovementSubmission).where(
            EmployeeMovementSubmission.status.not_in(INACTIVE_STATUSES),
            EmployeeMovementSubmission.match_status.in_(pending_states),
            EmployeeMovementSubmission.departure_at <= now + timedelta(hours=1),
        )
    ).unique())
    for sub in subs:
        compare(db, sub, th, now)
    db.commit()
    return len(subs)


# ---------------------------------------------------------------- CRUD


def _ensure_access(ctx: RequestContext, sub: EmployeeMovementSubmission) -> None:
    if ctx.has(Perm.SUBMISSIONS_READ):
        return
    if ctx.has(Perm.SUBMISSIONS_READ_OWN) and ctx.user and ctx.user.employee_id == sub.employee_id:
        return
    raise PermissionDenied("You cannot access this submission")


def _ensure_owner_or_any(ctx: RequestContext, employee_id: uuid.UUID) -> None:
    if ctx.has(Perm.SUBMISSIONS_CREATE_ANY):
        return
    if ctx.has(Perm.SUBMISSIONS_CREATE_OWN) and ctx.user and ctx.user.employee_id == employee_id:
        return
    raise PermissionDenied("You can only manage your own movement submissions")


def create(db: Session, ctx: RequestContext, data: SubmissionCreate) -> EmployeeMovementSubmission:
    employee_id = data.employee_id or (ctx.user.employee_id if ctx.user else None)
    if employee_id is None:
        raise ValidationFailed("employee_id is required (your account is not linked to an employee)")
    _ensure_owner_or_any(ctx, employee_id)
    employee = EmployeeRepository(db).get_or_404(employee_id)
    if employee.status != EmployeeStatus.ACTIVE:
        raise ValidationFailed("Employee is inactive")
    sub = EmployeeMovementSubmission(
        employee_id=employee_id,
        submitted_by_id=ctx.user_id,
        category=data.category,
        reason=data.reason,
        destination=data.destination,
        departure_at=data.departure_at,
        expected_return_at=data.expected_return_at,
        note=data.note,
        status=SubmissionStatus.PENDING,
    )
    SubmissionRepository(db).add(sub)
    compare(db, sub, settings_svc.load(db))
    audit_service.record(db, ctx, "submission.create", "movement_submission", sub.id,
                         {"employee_id": employee_id, "category": data.category})
    db.commit()
    return sub


def get(db: Session, ctx: RequestContext, sub_id: uuid.UUID) -> EmployeeMovementSubmission:
    sub = SubmissionRepository(db).get_or_404(sub_id)
    _ensure_access(ctx, sub)
    return sub


def update(db: Session, ctx: RequestContext, sub_id: uuid.UUID, data: SubmissionUpdate) -> EmployeeMovementSubmission:
    sub = SubmissionRepository(db).get_or_404(sub_id)
    _ensure_owner_or_any(ctx, sub.employee_id)
    if sub.status != SubmissionStatus.PENDING:
        raise ValidationFailed("Only pending submissions can be edited")
    changes = data.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(sub, key, value)
    if sub.expected_return_at <= sub.departure_at:
        raise ValidationFailed("expected_return_at must be after departure_at")
    compare(db, sub, settings_svc.load(db))
    audit_service.record(db, ctx, "submission.update", "movement_submission", sub.id,
                         {"fields": sorted(changes)})
    db.commit()
    return sub


def cancel(db: Session, ctx: RequestContext, sub_id: uuid.UUID) -> EmployeeMovementSubmission:
    sub = SubmissionRepository(db).get_or_404(sub_id)
    _ensure_owner_or_any(ctx, sub.employee_id)
    if sub.status in INACTIVE_STATUSES:
        raise ValidationFailed(f"Submission is already {sub.status}")
    sub.status = SubmissionStatus.CANCELLED
    compare(db, sub, settings_svc.load(db))
    audit_service.record(db, ctx, "submission.cancel", "movement_submission", sub.id)
    db.commit()
    return sub


def review(db: Session, ctx: RequestContext, sub_id: uuid.UUID, data: SubmissionReview) -> EmployeeMovementSubmission:
    sub = SubmissionRepository(db).get_or_404(sub_id)
    if sub.status != SubmissionStatus.PENDING:
        raise ValidationFailed("Only pending submissions can be reviewed")
    if ctx.user and ctx.user.employee_id == sub.employee_id:
        raise PermissionDenied("You cannot review your own submission")
    sub.status = data.decision
    sub.reviewed_by_id = ctx.user_id
    sub.reviewed_at = utcnow()
    sub.review_note = data.note
    compare(db, sub, settings_svc.load(db))
    audit_service.record(db, ctx, "submission.review", "movement_submission", sub.id,
                         {"decision": data.decision})
    realtime.queue(db, realtime.SUBMISSION_UPDATED, lambda: SubmissionOut.model_validate(sub).model_dump())
    db.commit()
    return sub


def recompare(db: Session, ctx: RequestContext, sub_id: uuid.UUID) -> EmployeeMovementSubmission:
    sub = get(db, ctx, sub_id)
    compare(db, sub, settings_svc.load(db))
    db.commit()
    return sub


def query(
    ctx: RequestContext,
    *,
    employee_id: uuid.UUID | None = None,
    status: SubmissionStatus | None = None,
    match_status: SubmissionMatchStatus | None = None,
    category: SubmissionCategory | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> Select:
    stmt = select(EmployeeMovementSubmission)
    if not ctx.has(Perm.SUBMISSIONS_READ):
        own = ctx.user.employee_id if ctx.user else None
        if own is None:
            raise PermissionDenied("Your account is not linked to an employee")
        stmt = stmt.where(EmployeeMovementSubmission.employee_id == own)
    elif employee_id:
        stmt = stmt.where(EmployeeMovementSubmission.employee_id == employee_id)
    if status:
        stmt = stmt.where(EmployeeMovementSubmission.status == status)
    if match_status:
        stmt = stmt.where(EmployeeMovementSubmission.match_status == match_status)
    if category:
        stmt = stmt.where(EmployeeMovementSubmission.category == category)
    if start:
        stmt = stmt.where(EmployeeMovementSubmission.departure_at >= start)
    if end:
        stmt = stmt.where(EmployeeMovementSubmission.departure_at < end)
    return stmt.order_by(EmployeeMovementSubmission.departure_at.desc())
