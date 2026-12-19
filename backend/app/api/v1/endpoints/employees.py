"""Departments, employees, profile photos, face enrolment and per-employee movement history."""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.api.deps import DbSession, Pagination, require
from app.core.config import settings
from app.core.exceptions import ValidationFailed
from app.core.permissions import Perm
from app.models import Department, DetectionEvent, MovementSession
from app.models.enums import EmployeeStatus, PresenceStatus, SessionType
from app.repositories.base import paginate
from app.repositories.repositories import DepartmentRepository, EmployeeRepository
from app.schemas.common import Message, Page
from app.schemas.employee import (
    DepartmentCreate,
    DepartmentOut,
    DepartmentUpdate,
    EmployeeCreate,
    EmployeeOut,
    EmployeeUpdate,
    FaceEnrollmentRequest,
    FaceProfileOut,
    FaceProfileRevoke,
)
from app.schemas.event import DetectionEventOut, MovementSessionOut, TimelineItem
from app.services import audit_service, employee_service
from app.services.context import RequestContext
from app.utils.time import range_bounds

router = APIRouter(tags=["Employees"])

EmpRead = Annotated[RequestContext, Depends(require(Perm.EMPLOYEES_READ))]
EmpWrite = Annotated[RequestContext, Depends(require(Perm.EMPLOYEES_WRITE))]

# ---------------------------------------------------------------- departments


@router.get("/departments", response_model=list[DepartmentOut], tags=["Departments"],
            summary="List departments")
def list_departments(db: DbSession, _: Annotated[RequestContext, Depends(require(Perm.DEPARTMENTS_READ))],
                     include_inactive: bool = False):
    stmt = select(Department).order_by(Department.name)
    if not include_inactive:
        stmt = stmt.where(Department.is_active.is_(True))
    return list(db.scalars(stmt))


@router.post("/departments", response_model=DepartmentOut, status_code=status.HTTP_201_CREATED,
             tags=["Departments"], summary="Create department")
def create_department(body: DepartmentCreate, db: DbSession,
                      ctx: Annotated[RequestContext, Depends(require(Perm.DEPARTMENTS_WRITE))]):
    return employee_service.create_department(db, ctx, body)


@router.get("/departments/{dept_id}", response_model=DepartmentOut, tags=["Departments"],
            summary="Get department")
def get_department(dept_id: uuid.UUID, db: DbSession,
                   _: Annotated[RequestContext, Depends(require(Perm.DEPARTMENTS_READ))]):
    return DepartmentRepository(db).get_or_404(dept_id)


@router.patch("/departments/{dept_id}", response_model=DepartmentOut, tags=["Departments"],
              summary="Update / deactivate department")
def update_department(dept_id: uuid.UUID, body: DepartmentUpdate, db: DbSession,
                      ctx: Annotated[RequestContext, Depends(require(Perm.DEPARTMENTS_WRITE))]):
    return employee_service.update_department(db, ctx, dept_id, body)


# ---------------------------------------------------------------- employees


@router.get("/employees", response_model=Page[EmployeeOut], summary="Search, filter and paginate employees")
def list_employees(
    db: DbSession, _: EmpRead, pg: Pagination,
    q: Annotated[str | None, Query(max_length=100, description="Name, employee ID or email")] = None,
    department_id: uuid.UUID | None = None,
    status_: Annotated[EmployeeStatus | None, Query(alias="status")] = None,
    presence_status: PresenceStatus | None = None,
    designation: Annotated[str | None, Query(max_length=120)] = None,
):
    stmt = EmployeeRepository(db).search(q, department_id, status_, presence_status, designation)
    items, total, pages = paginate(db, stmt, pg)
    return Page(items=[EmployeeOut.from_model(e) for e in items], total=total, page=pg.page,
                page_size=pg.page_size, pages=pages)


@router.post("/employees", response_model=EmployeeOut, status_code=status.HTTP_201_CREATED,
             summary="Register an employee")
def create_employee(body: EmployeeCreate, db: DbSession, ctx: EmpWrite):
    return EmployeeOut.from_model(employee_service.create_employee(db, ctx, body))


@router.get("/employees/{employee_id}", response_model=EmployeeOut, summary="Get employee")
def get_employee(employee_id: uuid.UUID, db: DbSession, _: EmpRead):
    return EmployeeOut.from_model(EmployeeRepository(db).get_or_404(employee_id))


@router.patch("/employees/{employee_id}", response_model=EmployeeOut, summary="Update employee")
def update_employee(employee_id: uuid.UUID, body: EmployeeUpdate, db: DbSession, ctx: EmpWrite):
    return EmployeeOut.from_model(employee_service.update_employee(db, ctx, employee_id, body))


@router.post("/employees/{employee_id}/deactivate", response_model=EmployeeOut, summary="Deactivate employee")
def deactivate_employee(employee_id: uuid.UUID, db: DbSession, ctx: EmpWrite):
    return EmployeeOut.from_model(employee_service.set_employee_status(db, ctx, employee_id, False))


@router.post("/employees/{employee_id}/activate", response_model=EmployeeOut, summary="Re-activate employee")
def activate_employee(employee_id: uuid.UUID, db: DbSession, ctx: EmpWrite):
    return EmployeeOut.from_model(employee_service.set_employee_status(db, ctx, employee_id, True))


# ---------------------------------------------------------------- photo


@router.put("/employees/{employee_id}/photo", response_model=EmployeeOut,
            summary="Upload / replace profile photo (JPEG, PNG, WEBP)")
async def upload_photo(employee_id: uuid.UUID, db: DbSession, ctx: EmpWrite,
                       file: Annotated[UploadFile, File(description="Image file")]):
    content = await file.read(settings.MAX_PHOTO_SIZE_BYTES + 1)
    if len(content) > settings.MAX_PHOTO_SIZE_BYTES:
        raise ValidationFailed("Profile photo is too large")
    from starlette.concurrency import run_in_threadpool

    employee = await run_in_threadpool(employee_service.save_profile_photo, db, ctx, employee_id, content)
    return EmployeeOut.from_model(employee)


@router.get("/employees/{employee_id}/photo", summary="Download profile photo",
            response_class=FileResponse)
def get_photo(employee_id: uuid.UUID, db: DbSession, _: EmpRead):
    path, media_type = employee_service.profile_photo_file(db, employee_id)
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, no-store"})


@router.delete("/employees/{employee_id}/photo", response_model=Message, summary="Delete profile photo")
def delete_photo(employee_id: uuid.UUID, db: DbSession, ctx: EmpWrite):
    employee_service.delete_profile_photo(db, ctx, employee_id)
    return Message(message="Profile photo removed")


# ---------------------------------------------------------------- face enrolment (restricted)

BioRead = Annotated[RequestContext, Depends(require(Perm.BIOMETRICS_READ))]
BioManage = Annotated[RequestContext, Depends(require(Perm.BIOMETRICS_MANAGE))]


@router.get("/employees/{employee_id}/face-profiles", response_model=list[FaceProfileOut],
            tags=["Face Enrollment"], summary="List face enrolment records (metadata only)")
def list_face_profiles(employee_id: uuid.UUID, db: DbSession, ctx: BioRead):
    profiles = employee_service.list_face_profiles(db, employee_id)
    audit_service.record(db, ctx, "biometric.view", "employee", employee_id)
    db.commit()
    return [FaceProfileOut.from_model(p) for p in profiles]


@router.post("/employees/{employee_id}/face-profiles", response_model=FaceProfileOut,
             status_code=status.HTTP_201_CREATED, tags=["Face Enrollment"],
             summary="Start face enrolment (requires recorded consent)")
def request_enrollment(employee_id: uuid.UUID, body: FaceEnrollmentRequest, db: DbSession, ctx: BioManage):
    return FaceProfileOut.from_model(employee_service.request_enrollment(db, ctx, employee_id, body))


@router.post("/face-profiles/{profile_id}/revoke", response_model=FaceProfileOut, tags=["Face Enrollment"],
             summary="Revoke a face profile (consent withdrawn / re-enrolment)")
def revoke_profile(profile_id: uuid.UUID, body: FaceProfileRevoke, db: DbSession, ctx: BioManage):
    return FaceProfileOut.from_model(employee_service.revoke_profile(db, ctx, profile_id, body.reason))


# ---------------------------------------------------------------- movement history


@router.get("/employees/{employee_id}/timeline", response_model=list[TimelineItem],
            tags=["Movement"], summary="Chronological movement history (events + sessions)")
def employee_timeline(
    employee_id: uuid.UUID, db: DbSession,
    _: Annotated[RequestContext, Depends(require(Perm.MOVEMENTS_READ))],
    start_date: date, end_date: date,
    include_zone_sessions: bool = True,
):
    if end_date < start_date or (end_date - start_date).days > 31:
        raise ValidationFailed("Date range must be valid and at most 31 days")
    EmployeeRepository(db).get_or_404(employee_id)
    ws, we = range_bounds(start_date, end_date)
    events = db.scalars(
        select(DetectionEvent).where(
            DetectionEvent.employee_id == employee_id,
            DetectionEvent.occurred_at >= ws, DetectionEvent.occurred_at < we,
        )
    ).unique()
    stmt = select(MovementSession).where(
        MovementSession.employee_id == employee_id,
        ((MovementSession.started_at >= ws) & (MovementSession.started_at < we))
        | ((MovementSession.started_at.is_(None)) & (MovementSession.ended_at >= ws)
           & (MovementSession.ended_at < we)),
    )
    if not include_zone_sessions:
        stmt = stmt.where(MovementSession.session_type == SessionType.OUTSIDE)
    items = [TimelineItem(kind="EVENT", at=e.occurred_at, event=DetectionEventOut.from_model(e)) for e in events]
    items += [TimelineItem(kind="SESSION", at=s.started_at or s.ended_at,
                           session=MovementSessionOut.model_validate(s))
              for s in db.scalars(stmt).unique()]
    items.sort(key=lambda i: i.at)
    return items
