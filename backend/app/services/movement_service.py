"""Derives movement sessions and presence from *reliable* detection events.

Rules
-----
* Only events whose identity is AUTO_ACCEPTED (confidence above threshold, enrolled
  employee) or VERIFIED by a human are used. Uncertain events never move anyone.
* OUTSIDE session = EXIT_DETECTED → next ENTRY_DETECTED.
  - EXIT while already outside  → previous session INCOMPLETE + MISSING_ENTRY.
  - ENTRY after ENTRY (no exit)  → INCOMPLETE session with MISSING_EXIT (no start).
  - EXIT/ENTRY spanning the local day boundary → OVERNIGHT (end-of-day departure;
    excluded from outside-duration totals).
  - Repeated same-type events inside `event_dedupe_seconds` are ignored.
* ZONE session = ZONE_ENTERED → ZONE_EXITED (or implicit close on entering another
  zone / leaving the premises). Identity comes from per-event face recognition; camera
  tracking IDs are never used to link identities across cameras.
* Presence is derived: OUTSIDE iff an OUTSIDE session is open; INSIDE if the employee
  has boundary history; otherwise UNKNOWN.
* Events arriving out of order (or changed by review) trigger a replay of that
  employee's sessions from the start of the event's local day. Manual and
  human-corrected sessions are never deleted by a replay.
* Original detection events are never modified (only `processed_at` bookkeeping).
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, ValidationFailed
from app.models import CorrectionRecord, DetectionEvent, Employee, MovementSession, Zone
from app.models.enums import (
    AlertSeverity,
    AlertType,
    EventType,
    PresenceStatus,
    RecordSource,
    ReviewStatus,
    SessionStatus,
    SessionType,
)
from app.repositories.repositories import EmployeeRepository, SessionRepository
from app.schemas.event import ManualSessionCreate, MovementSessionOut, SessionCorrectionRequest
from app.services import alert_service, audit_service, realtime
from app.services.context import RequestContext
from app.services.settings_service import Thresholds
from app.utils.time import day_bounds, local_date_of, utcnow

RELIABLE = (ReviewStatus.AUTO_ACCEPTED, ReviewStatus.VERIFIED)
BOUNDARY_EVENTS = (EventType.ENTRY_DETECTED, EventType.EXIT_DETECTED)
ZONE_EVENTS = (EventType.ZONE_ENTERED, EventType.ZONE_EXITED)
MOVEMENT_EVENTS = BOUNDARY_EVENTS + ZONE_EVENTS

FLAG_MISSING_ENTRY = "MISSING_ENTRY"
FLAG_MISSING_EXIT = "MISSING_EXIT"
FLAG_MISSING_ZONE_ENTRY = "MISSING_ZONE_ENTRY"
FLAG_IMPLICIT_CLOSE = "IMPLICIT_CLOSE"
FLAG_CLOSED_BY_EXIT = "CLOSED_BY_EXIT"
FLAG_SEEN_INSIDE = "ZONE_ACTIVITY_WHILE_OUTSIDE"

COUNTED_STATUSES = (SessionStatus.OPEN, SessionStatus.CLOSED)


def is_reliable(event: DetectionEvent) -> bool:
    return event.employee_id is not None and event.review_status in RELIABLE


# ---------------------------------------------------------------- helpers


def _add_flag(session: MovementSession, flag: str) -> None:
    session.flags = sorted({*(session.flags or []), flag})


def _close(session: MovementSession, at: datetime, end_event_id: uuid.UUID | None,
           flag: str | None = None) -> None:
    session.ended_at = at
    session.end_event_id = end_event_id
    if session.started_at is not None:
        session.duration_seconds = max(0, int((at - session.started_at).total_seconds()))
        if (session.session_type == SessionType.OUTSIDE
                and local_date_of(session.started_at) != local_date_of(at)):
            session.status = SessionStatus.OVERNIGHT
        else:
            session.status = SessionStatus.CLOSED
    else:
        session.status = SessionStatus.INCOMPLETE
    if flag:
        _add_flag(session, flag)


def _previous_boundary(db: Session, employee_id: uuid.UUID, at: datetime,
                       exclude_id: uuid.UUID) -> DetectionEvent | None:
    return db.scalars(
        select(DetectionEvent)
        .where(
            DetectionEvent.employee_id == employee_id,
            DetectionEvent.event_type.in_(BOUNDARY_EVENTS),
            DetectionEvent.review_status.in_(RELIABLE),
            DetectionEvent.processed_at.is_not(None),
            DetectionEvent.occurred_at <= at,
            DetectionEvent.id != exclude_id,
        )
        .order_by(DetectionEvent.occurred_at.desc())
        .limit(1)
    ).first()


def _is_duplicate(prev: DetectionEvent | None, event: DetectionEvent, window: int) -> bool:
    return (
        prev is not None
        and prev.event_type == event.event_type
        and (event.occurred_at - prev.occurred_at).total_seconds() <= window
    )


def _human_outside_between(db: Session, employee_id: uuid.UUID, start: datetime | None,
                           end: datetime) -> bool:
    """True if a manual/corrected OUTSIDE session already explains a gap."""
    stmt = select(MovementSession.id).where(
        MovementSession.employee_id == employee_id,
        MovementSession.session_type == SessionType.OUTSIDE,
        MovementSession.status != SessionStatus.VOID,
        or_(MovementSession.source == RecordSource.MANUAL, MovementSession.is_corrected.is_(True)),
        MovementSession.ended_at.is_not(None),
        MovementSession.ended_at <= end,
    )
    if start is not None:
        stmt = stmt.where(MovementSession.ended_at >= start)
    return db.scalar(stmt.limit(1)) is not None


# ---------------------------------------------------------------- presence


def recompute_presence(db: Session, employee: Employee) -> bool:
    """Derive presence from sessions/events. Returns True if presence changed."""
    db.flush()
    before = (employee.presence_status, employee.presence_updated_at)
    open_outside = db.scalars(
        select(MovementSession)
        .where(
            MovementSession.employee_id == employee.id,
            MovementSession.session_type == SessionType.OUTSIDE,
            MovementSession.status == SessionStatus.OPEN,
        )
        .order_by(MovementSession.started_at.desc())
    ).first()
    if open_outside is not None:
        employee.presence_status = PresenceStatus.OUTSIDE
        employee.presence_updated_at = open_outside.started_at
        employee.current_zone_id = None
    else:
        last_entry = db.scalar(
            select(DetectionEvent.occurred_at)
            .where(
                DetectionEvent.employee_id == employee.id,
                DetectionEvent.event_type == EventType.ENTRY_DETECTED,
                DetectionEvent.review_status.in_(RELIABLE),
                DetectionEvent.processed_at.is_not(None),
            )
            .order_by(DetectionEvent.occurred_at.desc())
            .limit(1)
        )
        last_close = db.scalar(
            select(MovementSession.ended_at)
            .where(
                MovementSession.employee_id == employee.id,
                MovementSession.session_type == SessionType.OUTSIDE,
                MovementSession.status != SessionStatus.VOID,
                MovementSession.ended_at.is_not(None),
            )
            .order_by(MovementSession.ended_at.desc())
            .limit(1)
        )
        moments = [m for m in (last_entry, last_close) if m is not None]
        if moments:
            employee.presence_status = PresenceStatus.INSIDE
            employee.presence_updated_at = max(moments)
        else:
            employee.presence_status = PresenceStatus.UNKNOWN
            employee.presence_updated_at = None
    # current zone = open zone session (if inside)
    if employee.presence_status != PresenceStatus.OUTSIDE:
        open_zone = db.scalars(
            select(MovementSession)
            .where(
                MovementSession.employee_id == employee.id,
                MovementSession.session_type == SessionType.ZONE,
                MovementSession.status == SessionStatus.OPEN,
            )
            .order_by(MovementSession.started_at.desc())
        ).first()
        employee.current_zone_id = open_zone.zone_id if open_zone else None
    changed = before != (employee.presence_status, employee.presence_updated_at)
    if changed:
        realtime.queue(db, realtime.PRESENCE_CHANGED, {
            "employee_id": employee.id,
            "employee_code": employee.employee_code,
            "full_name": employee.full_name,
            "presence_status": employee.presence_status,
            "presence_updated_at": employee.presence_updated_at,
            "current_zone_id": employee.current_zone_id,
        })
    return changed


# ---------------------------------------------------------------- event application


def _apply_boundary(db: Session, event: DetectionEvent, th: Thresholds) -> MovementSession | None:
    repo = SessionRepository(db)
    emp_id = event.employee_id
    assert emp_id is not None
    t = event.occurred_at
    prev = _previous_boundary(db, emp_id, t, event.id)
    if _is_duplicate(prev, event, th.event_dedupe_seconds):
        return None

    if event.event_type == EventType.EXIT_DETECTED:
        for zone_session in repo.open_sessions(emp_id, SessionType.ZONE):
            _close(zone_session, t, event.id, FLAG_CLOSED_BY_EXIT)
        current = repo.open_session(emp_id, SessionType.OUTSIDE)
        if current is not None:
            current.status = SessionStatus.INCOMPLETE
            _add_flag(current, FLAG_MISSING_ENTRY)
        session = MovementSession(
            employee_id=emp_id,
            session_type=SessionType.OUTSIDE,
            started_at=t,
            status=SessionStatus.OPEN,
            source=RecordSource.AI,
            start_event_id=event.id,
            flags=[],
        )
        repo.add(session)
        _frequent_exit_check(db, emp_id, t, event, th)
        return session

    # ENTRY_DETECTED
    current = repo.open_session(emp_id, SessionType.OUTSIDE)
    if current is not None and current.started_at is not None and current.started_at <= t:
        _close(current, t, event.id)
        return current
    if prev is not None and prev.event_type == EventType.ENTRY_DETECTED:
        if _human_outside_between(db, emp_id, prev.occurred_at, t):
            return None
        session = MovementSession(
            employee_id=emp_id,
            session_type=SessionType.OUTSIDE,
            started_at=None,
            ended_at=t,
            status=SessionStatus.INCOMPLETE,
            source=RecordSource.AI,
            end_event_id=event.id,
            flags=[FLAG_MISSING_EXIT],
        )
        repo.add(session)
        return session
    return None  # first arrival: no outside interval


def _apply_zone(db: Session, event: DetectionEvent) -> MovementSession | None:
    if event.zone_id is None:
        return None
    repo = SessionRepository(db)
    emp_id = event.employee_id
    assert emp_id is not None
    t = event.occurred_at

    if event.event_type == EventType.ZONE_ENTERED:
        same = repo.open_session(emp_id, SessionType.ZONE, event.zone_id)
        if same is not None:
            return None  # already in this zone
        for other in repo.open_sessions(emp_id, SessionType.ZONE):
            if other.started_at is not None and other.started_at <= t:
                _close(other, t, event.id, FLAG_IMPLICIT_CLOSE)
        outside = repo.open_session(emp_id, SessionType.OUTSIDE)
        if outside is not None:
            # Seen indoors while an exit is open: flag for review, do not infer an entry.
            _add_flag(outside, FLAG_SEEN_INSIDE)
        session = MovementSession(
            employee_id=emp_id,
            session_type=SessionType.ZONE,
            zone_id=event.zone_id,
            started_at=t,
            status=SessionStatus.OPEN,
            source=RecordSource.AI,
            start_event_id=event.id,
            flags=[],
        )
        repo.add(session)
        zone = db.get(Zone, event.zone_id)
        if zone is not None and zone.is_restricted:
            alert_service.raise_alert(
                db,
                alert_type=AlertType.UNEXPECTED_MOVEMENT,
                severity=AlertSeverity.MEDIUM,
                title=f"Possible unexpected movement into restricted zone '{zone.name}'",
                message="Employee detected entering a zone marked as restricted. Please review.",
                employee_id=emp_id,
                camera_id=event.camera_id,
                zone_id=zone.id,
                detection_event_id=event.id,
                dedupe_key=f"UNEXPECTED_MOVEMENT:{event.id}",
            )
        return session

    # ZONE_EXITED
    same = repo.open_session(emp_id, SessionType.ZONE, event.zone_id)
    if same is not None and same.started_at is not None and same.started_at <= t:
        _close(same, t, event.id)
        return same
    session = MovementSession(
        employee_id=emp_id,
        session_type=SessionType.ZONE,
        zone_id=event.zone_id,
        started_at=None,
        ended_at=t,
        status=SessionStatus.INCOMPLETE,
        source=RecordSource.AI,
        end_event_id=event.id,
        flags=[FLAG_MISSING_ZONE_ENTRY],
    )
    repo.add(session)
    return session


def _frequent_exit_check(db: Session, emp_id: uuid.UUID, t: datetime, event: DetectionEvent,
                         th: Thresholds) -> None:
    day = local_date_of(t)
    start, end = day_bounds(day)
    db.flush()
    count = len(
        db.scalars(
            select(MovementSession.id).where(
                MovementSession.employee_id == emp_id,
                MovementSession.session_type == SessionType.OUTSIDE,
                MovementSession.status != SessionStatus.VOID,
                MovementSession.started_at >= start,
                MovementSession.started_at < end,
            )
        ).all()
    )
    if count >= th.frequent_exit_count:
        alert_service.raise_alert(
            db,
            alert_type=AlertType.FREQUENT_EXIT,
            severity=AlertSeverity.MEDIUM,
            title="Frequent exit indicator",
            message=f"{count} exits detected on {day.isoformat()} "
                    f"(threshold {th.frequent_exit_count}). Requires review.",
            employee_id=emp_id,
            camera_id=event.camera_id,
            detection_event_id=event.id,
            dedupe_key=f"FREQUENT_EXIT:{emp_id}:{day.isoformat()}",
            details={"exit_count": count, "date": day.isoformat()},
        )


def _apply(db: Session, event: DetectionEvent, th: Thresholds) -> MovementSession | None:
    session = None
    if event.event_type in BOUNDARY_EVENTS:
        session = _apply_boundary(db, event, th)
    elif event.event_type in ZONE_EVENTS:
        session = _apply_zone(db, event)
    event.processed_at = utcnow()
    return session


def _touch_last_seen(db: Session, event: DetectionEvent) -> None:
    employee = db.get(Employee, event.employee_id)
    if employee is not None and (employee.last_seen_at is None or event.occurred_at >= employee.last_seen_at):
        employee.last_seen_at = event.occurred_at
        employee.last_seen_camera_id = event.camera_id


def _has_later_processed(db: Session, event: DetectionEvent) -> bool:
    return db.scalar(
        select(DetectionEvent.id)
        .where(
            DetectionEvent.employee_id == event.employee_id,
            DetectionEvent.event_type.in_(MOVEMENT_EVENTS),
            DetectionEvent.review_status.in_(RELIABLE),
            DetectionEvent.processed_at.is_not(None),
            DetectionEvent.occurred_at > event.occurred_at,
            DetectionEvent.id != event.id,
        )
        .limit(1)
    ) is not None


def process_event(db: Session, event: DetectionEvent, th: Thresholds) -> None:
    """Apply a reliable event to movement state (incrementally, or via replay if late)."""
    if not is_reliable(event):
        return
    _touch_last_seen(db, event)
    if event.event_type not in MOVEMENT_EVENTS:
        event.processed_at = utcnow()
        return
    employee = db.get(Employee, event.employee_id)
    if _has_later_processed(db, event):
        replay_employee(db, event.employee_id, event.occurred_at, th)
    else:
        session = _apply(db, event, th)
        if session is not None:
            realtime.queue(db, realtime.SESSION_UPDATED,
                           lambda: MovementSessionOut.model_validate(session).model_dump())
    if employee is not None:
        recompute_presence(db, employee)
    if event.event_type in BOUNDARY_EVENTS:
        from app.services import submission_service

        submission_service.refresh_for_employee(db, event.employee_id, event.occurred_at)


def replay_employee(db: Session, employee_id: uuid.UUID, since: datetime, th: Thresholds) -> int:
    """Rebuild AI-derived sessions for an employee from the start of `since`'s local day."""
    day_start, _ = day_bounds(local_date_of(since))
    db.flush()
    ai_uncorrected = (
        (MovementSession.employee_id == employee_id)
        & (MovementSession.source == RecordSource.AI)
        & (MovementSession.is_corrected.is_(False))
    )
    # Sessions that started before the window but were closed inside it: reopen.
    for session in db.scalars(
        select(MovementSession).where(
            ai_uncorrected,
            MovementSession.started_at < day_start,
            MovementSession.ended_at >= day_start,
        )
    ).unique():
        session.ended_at = None
        session.end_event_id = None
        session.duration_seconds = None
        session.status = SessionStatus.OPEN
        session.flags = [f for f in (session.flags or []) if f not in (FLAG_IMPLICIT_CLOSE, FLAG_CLOSED_BY_EXIT)]
    db.flush()
    # Sessions created inside the window (or with no start but ending inside it): delete.
    db.execute(
        delete(MovementSession).where(
            ai_uncorrected,
            or_(
                MovementSession.started_at >= day_start,
                (MovementSession.started_at.is_(None)) & (MovementSession.ended_at >= day_start),
            ),
        ).execution_options(synchronize_session=False)
    )
    db.execute(
        update(DetectionEvent)
        .where(
            DetectionEvent.employee_id == employee_id,
            DetectionEvent.event_type.in_(MOVEMENT_EVENTS),
            DetectionEvent.occurred_at >= day_start,
        )
        .values(processed_at=None)
        .execution_options(synchronize_session=False)
    )
    db.expire_all()
    events = list(
        db.scalars(
            select(DetectionEvent)
            .where(
                DetectionEvent.employee_id == employee_id,
                DetectionEvent.event_type.in_(MOVEMENT_EVENTS),
                DetectionEvent.review_status.in_(RELIABLE),
                DetectionEvent.occurred_at >= day_start,
            )
            .order_by(DetectionEvent.occurred_at, DetectionEvent.received_at)
        ).unique()
    )
    for ev in events:
        _apply(db, ev, th)
        db.flush()
    employee = db.get(Employee, employee_id)
    if employee is not None:
        recompute_presence(db, employee)
    return len(events)


# ---------------------------------------------------------------- manual corrections


def _snapshot(session: MovementSession) -> dict:
    return {
        "started_at": session.started_at.isoformat() if session.started_at else None,
        "ended_at": session.ended_at.isoformat() if session.ended_at else None,
        "status": str(session.status),
        "duration_seconds": session.duration_seconds,
        "flags": list(session.flags or []),
    }


def _check_outside_overlap(db: Session, employee_id: uuid.UUID, start: datetime, end: datetime | None,
                           exclude_id: uuid.UUID | None = None) -> None:
    far_future = start + timedelta(days=3650)
    for other in SessionRepository(db).overlapping(
        start, end or far_future, session_type=SessionType.OUTSIDE, employee_id=employee_id,
        include_statuses=(SessionStatus.OPEN, SessionStatus.CLOSED, SessionStatus.OVERNIGHT),
    ):
        if other.id == exclude_id or other.started_at is None:
            continue
        other_end = other.ended_at or far_future
        if other.started_at < (end or far_future) and other_end > start:
            raise ConflictError("The interval overlaps an existing outside session",
                                details={"session_id": str(other.id)})


def create_manual_session(db: Session, ctx: RequestContext, data: ManualSessionCreate) -> MovementSession:
    employee = EmployeeRepository(db).get_or_404(data.employee_id)
    if data.session_type == SessionType.ZONE:
        if db.get(Zone, data.zone_id) is None:
            raise ValidationFailed("Zone not found")
    else:
        _check_outside_overlap(db, employee.id, data.started_at, data.ended_at)
    session = MovementSession(
        employee_id=employee.id,
        session_type=data.session_type,
        zone_id=data.zone_id if data.session_type == SessionType.ZONE else None,
        started_at=data.started_at,
        status=SessionStatus.OPEN,
        source=RecordSource.MANUAL,
        flags=[],
        notes=data.reason,
    )
    if data.ended_at:
        _close(session, data.ended_at, None)
        if session.status == SessionStatus.OVERNIGHT:
            session.status = SessionStatus.CLOSED  # human-entered intervals are taken as-is
    SessionRepository(db).add(session)
    db.add(CorrectionRecord(
        entity_type="movement_session", entity_id=session.id, action="CREATE_MANUAL",
        before=None, after=_snapshot(session), reason=data.reason, corrected_by_id=ctx.user_id,
    ))
    audit_service.record(db, ctx, "movement.manual_create", "movement_session", session.id,
                         {"employee_id": employee.id, "type": data.session_type})
    recompute_presence(db, employee)
    from app.services import submission_service

    submission_service.refresh_for_employee(db, employee.id, data.started_at)
    db.commit()
    return session


def correct_session(db: Session, ctx: RequestContext, session_id: uuid.UUID,
                    data: SessionCorrectionRequest) -> MovementSession:
    session = SessionRepository(db).get_or_404(session_id)
    if session.status == SessionStatus.VOID:
        raise ConflictError("Session has been voided")
    before = _snapshot(session)
    if data.void:
        session.status = SessionStatus.VOID
    else:
        start = data.started_at if data.started_at is not None else session.started_at
        end = data.ended_at if data.ended_at is not None else session.ended_at
        if start and end and end < start:
            raise ValidationFailed("ended_at must be after started_at")
        if start and session.session_type == SessionType.OUTSIDE:
            _check_outside_overlap(db, session.employee_id, start, end, exclude_id=session.id)
        session.started_at = start
        if end is not None:
            _close(session, end, session.end_event_id)
            if session.status == SessionStatus.OVERNIGHT:
                session.status = SessionStatus.CLOSED
        else:
            session.ended_at = None
            session.duration_seconds = None
            session.status = SessionStatus.OPEN if start else SessionStatus.INCOMPLETE
        if start and end:
            session.flags = [f for f in (session.flags or [])
                             if f not in (FLAG_MISSING_ENTRY, FLAG_MISSING_EXIT, FLAG_MISSING_ZONE_ENTRY)]
    session.is_corrected = True
    db.add(CorrectionRecord(
        entity_type="movement_session", entity_id=session.id,
        action="VOID" if data.void else "CORRECT", before=before, after=_snapshot(session),
        reason=data.reason, corrected_by_id=ctx.user_id,
    ))
    audit_service.record(db, ctx, "movement.correct", "movement_session", session.id,
                         {"void": data.void})
    employee = db.get(Employee, session.employee_id)
    if employee is not None:
        recompute_presence(db, employee)
    from app.services import submission_service

    submission_service.refresh_for_employee(
        db, session.employee_id, session.started_at or session.ended_at or utcnow()
    )
    realtime.queue(db, realtime.SESSION_UPDATED,
                   lambda: MovementSessionOut.model_validate(session).model_dump())
    db.commit()
    return session
