"""Entry/exit sessions, indoor zone sessions, presence and manual corrections."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select

from app.api.deps import DbSession, Pagination, require
from app.core.permissions import Perm
from app.models import Employee, MovementSession
from app.models.enums import EmployeeStatus, PresenceStatus, RecordSource, SessionStatus, SessionType
from app.repositories.base import paginate
from app.repositories.repositories import SessionRepository
from app.schemas.camera import ZoneBrief
from app.schemas.common import Page
from app.schemas.employee import EmployeeBrief
from app.schemas.event import (
    CorrectionRecordOut,
    ManualSessionCreate,
    MovementSessionOut,
    PresenceOut,
    SessionCorrectionRequest,
)
from app.services import event_service, movement_service
from app.services.context import RequestContext

router = APIRouter(prefix="/movements", tags=["Movement"])

MvRead = Annotated[RequestContext, Depends(require(Perm.MOVEMENTS_READ))]
MvCorrect = Annotated[RequestContext, Depends(require(Perm.MOVEMENTS_CORRECT))]


@router.get("/sessions", response_model=Page[MovementSessionOut],
            summary="List outside (entry/exit) and zone sessions")
def list_sessions(
    db: DbSession, _: MvRead, pg: Pagination,
    session_type: SessionType | None = None,
    employee_id: uuid.UUID | None = None,
    zone_id: uuid.UUID | None = None,
    status_: Annotated[SessionStatus | None, Query(alias="status")] = None,
    source: RecordSource | None = None,
    flagged_only: bool = False,
    start: datetime | None = None,
    end: datetime | None = None,
):
    stmt = select(MovementSession)
    if session_type:
        stmt = stmt.where(MovementSession.session_type == session_type)
    if employee_id:
        stmt = stmt.where(MovementSession.employee_id == employee_id)
    if zone_id:
        stmt = stmt.where(MovementSession.zone_id == zone_id)
    if status_:
        stmt = stmt.where(MovementSession.status == status_)
    if source:
        stmt = stmt.where(MovementSession.source == source)
    if flagged_only:
        stmt = stmt.where(MovementSession.status == SessionStatus.INCOMPLETE)
    if start:
        stmt = stmt.where((MovementSession.started_at >= start) | (MovementSession.ended_at >= start))
    if end:
        stmt = stmt.where((MovementSession.started_at < end) | (MovementSession.ended_at < end))
    stmt = stmt.order_by(MovementSession.created_at.desc())
    items, total, pages = paginate(db, stmt, pg)
    return Page(items=items, total=total, page=pg.page, page_size=pg.page_size, pages=pages)


@router.get("/sessions/{session_id}", response_model=MovementSessionOut, summary="Get session")
def get_session(session_id: uuid.UUID, db: DbSession, _: MvRead):
    return SessionRepository(db).get_or_404(session_id)


@router.post("/sessions", response_model=MovementSessionOut, status_code=status.HTTP_201_CREATED,
             summary="Add a manual entry/exit (or zone) record")
def create_manual(body: ManualSessionCreate, db: DbSession, ctx: MvCorrect):
    return movement_service.create_manual_session(db, ctx, body)


@router.post("/sessions/{session_id}/correct", response_model=MovementSessionOut,
             summary="Correct or void a session (audited; AI events stay unchanged)")
def correct(session_id: uuid.UUID, body: SessionCorrectionRequest, db: DbSession, ctx: MvCorrect):
    return movement_service.correct_session(db, ctx, session_id, body)


@router.get("/sessions/{session_id}/corrections", response_model=list[CorrectionRecordOut],
            summary="Correction history of a session")
def session_corrections(session_id: uuid.UUID, db: DbSession, _: MvRead):
    SessionRepository(db).get_or_404(session_id)
    return event_service.corrections_for(db, "movement_session", session_id)


@router.get("/presence", response_model=list[PresenceOut],
            summary="Current inside/outside state of active employees")
def presence(db: DbSession, _: MvRead, presence_status: PresenceStatus | None = None,
             department_id: uuid.UUID | None = None):
    stmt = select(Employee).where(Employee.status == EmployeeStatus.ACTIVE)
    if presence_status:
        stmt = stmt.where(Employee.presence_status == presence_status)
    if department_id:
        stmt = stmt.where(Employee.department_id == department_id)
    employees = list(db.scalars(stmt.order_by(Employee.full_name)).unique())
    open_outside = {
        s.employee_id: s
        for s in db.scalars(
            select(MovementSession).where(
                MovementSession.session_type == SessionType.OUTSIDE,
                MovementSession.status == SessionStatus.OPEN,
            )
        ).unique()
    }
    out = []
    for e in employees:
        s = open_outside.get(e.id)
        out.append(PresenceOut(
            employee=EmployeeBrief.model_validate(e),
            presence_status=str(e.presence_status),
            presence_updated_at=e.presence_updated_at,
            current_zone=ZoneBrief.model_validate(e.current_zone) if e.current_zone else None,
            last_seen_at=e.last_seen_at,
            open_outside_session_id=s.id if s else None,
            outside_since=s.started_at if s else None,
        ))
    return out
