"""Departments, employees, profile photos and the face-enrolment workflow."""

import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError, ValidationFailed
from app.core.security import encrypt_value
from app.models import Department, Employee, EmployeeFaceProfile
from app.models.enums import EmployeeStatus, FaceProfileStatus
from app.repositories.repositories import (
    DepartmentRepository,
    EmployeeRepository,
    FaceProfileRepository,
    UserRepository,
    ZoneRepository,
)
from app.schemas.employee import (
    DepartmentCreate,
    DepartmentUpdate,
    EmployeeCreate,
    EmployeeUpdate,
    FaceEnrollmentRequest,
)
from app.schemas.service import EnrollmentResult
from app.services import audit_service
from app.services.context import RequestContext
from app.utils.time import utcnow

# ---------------------------------------------------------------- departments


def create_department(db: Session, ctx: RequestContext, data: DepartmentCreate) -> Department:
    exists = db.scalar(
        select(Department).where((Department.name == data.name) | (Department.code == data.code.upper()))
    )
    if exists:
        raise ConflictError("A department with this name or code already exists")
    dept = Department(name=data.name, code=data.code.upper(), description=data.description)
    DepartmentRepository(db).add(dept)
    audit_service.record(db, ctx, "department.create", "department", dept.id, {"name": dept.name})
    db.commit()
    return dept


def update_department(db: Session, ctx: RequestContext, dept_id: uuid.UUID, data: DepartmentUpdate) -> Department:
    dept = DepartmentRepository(db).get_or_404(dept_id)
    changes = data.model_dump(exclude_unset=True)
    if "code" in changes and changes["code"]:
        changes["code"] = changes["code"].upper()
    for key, value in changes.items():
        setattr(dept, key, value)
    audit_service.record(db, ctx, "department.update", "department", dept.id, {"fields": sorted(changes)})
    db.commit()
    return dept


# ---------------------------------------------------------------- employees


def _validate_refs(db: Session, department_id, designated_zone_id) -> None:
    if department_id is not None:
        DepartmentRepository(db).get_or_404(department_id)
    if designated_zone_id is not None:
        ZoneRepository(db).get_or_404(designated_zone_id)


def create_employee(db: Session, ctx: RequestContext, data: EmployeeCreate) -> Employee:
    repo = EmployeeRepository(db)
    if repo.by_code(data.employee_code):
        raise ConflictError("An employee with this employee ID already exists")
    if data.email and db.scalar(select(Employee).where(Employee.email == data.email.lower())):
        raise ConflictError("An employee with this email already exists")
    _validate_refs(db, data.department_id, data.designated_zone_id)
    payload = data.model_dump()
    if payload.get("email"):
        payload["email"] = payload["email"].lower()
    employee = Employee(**payload)
    repo.add(employee)
    audit_service.record(db, ctx, "employee.create", "employee", employee.id,
                         {"employee_code": employee.employee_code})
    db.commit()
    db.refresh(employee)
    return employee


def update_employee(db: Session, ctx: RequestContext, employee_id: uuid.UUID, data: EmployeeUpdate) -> Employee:
    employee = EmployeeRepository(db).get_or_404(employee_id)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("email"):
        changes["email"] = changes["email"].lower()
        clash = db.scalar(select(Employee).where(Employee.email == changes["email"], Employee.id != employee.id))
        if clash:
            raise ConflictError("An employee with this email already exists")
    _validate_refs(db, changes.get("department_id"), changes.get("designated_zone_id"))
    for key, value in changes.items():
        setattr(employee, key, value)
    audit_service.record(db, ctx, "employee.update", "employee", employee.id, {"fields": sorted(changes)})
    db.commit()
    db.refresh(employee)
    return employee


def set_employee_status(db: Session, ctx: RequestContext, employee_id: uuid.UUID, active: bool) -> Employee:
    employee = EmployeeRepository(db).get_or_404(employee_id)
    employee.status = EmployeeStatus.ACTIVE if active else EmployeeStatus.INACTIVE
    if not active:
        # Deactivated employees can no longer sign in to self-service.
        user = UserRepository(db).by_employee(employee.id)
        if user is not None:
            user.is_active = False
    audit_service.record(db, ctx, "employee.activate" if active else "employee.deactivate",
                         "employee", employee.id)
    db.commit()
    return employee


# ---------------------------------------------------------------- photos

_PHOTO_SIGNATURES = {
    b"\xff\xd8\xff": ("image/jpeg", ".jpg"),
    b"\x89PNG\r\n\x1a\n": ("image/png", ".png"),
    b"RIFF": ("image/webp", ".webp"),
}


def _sniff_image(content: bytes) -> tuple[str, str]:
    for sig, info in _PHOTO_SIGNATURES.items():
        if content.startswith(sig):
            if sig == b"RIFF" and content[8:12] != b"WEBP":
                continue
            return info
    raise ValidationFailed("Profile photo must be a JPEG, PNG or WEBP image")


def photos_dir() -> Path:
    path = Path(settings.MEDIA_DIR) / "photos"
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_profile_photo(db: Session, ctx: RequestContext, employee_id: uuid.UUID, content: bytes) -> Employee:
    employee = EmployeeRepository(db).get_or_404(employee_id)
    if len(content) == 0:
        raise ValidationFailed("Empty file")
    if len(content) > settings.MAX_PHOTO_SIZE_BYTES:
        raise ValidationFailed("Profile photo is too large")
    _, ext = _sniff_image(content)
    filename = f"{employee.id}_{uuid.uuid4().hex}{ext}"
    target = photos_dir() / filename
    target.write_bytes(content)
    old = employee.profile_photo_path
    employee.profile_photo_path = filename
    audit_service.record(db, ctx, "employee.photo_upload", "employee", employee.id)
    db.commit()
    if old:
        (photos_dir() / Path(old).name).unlink(missing_ok=True)
    return employee


def profile_photo_file(db: Session, employee_id: uuid.UUID) -> tuple[Path, str]:
    employee = EmployeeRepository(db).get_or_404(employee_id)
    if not employee.profile_photo_path:
        raise NotFoundError("Employee has no profile photo")
    path = photos_dir() / Path(employee.profile_photo_path).name  # never trust stored path segments
    if not path.is_file():
        raise NotFoundError("Profile photo file missing")
    media_type, _ = _sniff_image(path.read_bytes()[:16])
    return path, media_type


def delete_profile_photo(db: Session, ctx: RequestContext, employee_id: uuid.UUID) -> None:
    employee = EmployeeRepository(db).get_or_404(employee_id)
    if employee.profile_photo_path:
        (photos_dir() / Path(employee.profile_photo_path).name).unlink(missing_ok=True)
        employee.profile_photo_path = None
        audit_service.record(db, ctx, "employee.photo_delete", "employee", employee.id)
        db.commit()


# ---------------------------------------------------------------- face enrolment


def list_face_profiles(db: Session, employee_id: uuid.UUID) -> list[EmployeeFaceProfile]:
    EmployeeRepository(db).get_or_404(employee_id)
    return list(
        db.scalars(
            select(EmployeeFaceProfile)
            .where(EmployeeFaceProfile.employee_id == employee_id)
            .order_by(EmployeeFaceProfile.created_at.desc())
        )
    )


def request_enrollment(
    db: Session, ctx: RequestContext, employee_id: uuid.UUID, data: FaceEnrollmentRequest
) -> EmployeeFaceProfile:
    """Explicit enrolment workflow step 1: record consent and create a PENDING profile.

    The AI engine then captures samples, stores the template in its own secure store and
    reports back via the internal API (step 2). No images/embeddings reach this database.
    """
    employee = EmployeeRepository(db).get_or_404(employee_id)
    if employee.status != EmployeeStatus.ACTIVE:
        raise ValidationFailed("Cannot enrol an inactive employee")
    if not data.consent_obtained:
        raise ValidationFailed("Face enrolment requires the employee's explicit consent")
    active = db.scalar(
        select(EmployeeFaceProfile).where(
            EmployeeFaceProfile.employee_id == employee_id,
            EmployeeFaceProfile.status.in_([FaceProfileStatus.PENDING, FaceProfileStatus.ENROLLED]),
        )
    )
    if active:
        raise ConflictError("Employee already has a pending or enrolled face profile; revoke it first")
    profile = EmployeeFaceProfile(
        employee_id=employee_id,
        status=FaceProfileStatus.PENDING,
        consent_obtained=True,
        consent_recorded_at=utcnow(),
        consent_recorded_by_id=ctx.user_id,
        consent_document_ref=data.consent_document_ref,
        notes=data.notes,
    )
    FaceProfileRepository(db).add(profile)
    audit_service.record(db, ctx, "biometric.enrollment_requested", "employee_face_profile", profile.id,
                         {"employee_id": employee_id})
    db.commit()
    return profile


def revoke_profile(db: Session, ctx: RequestContext, profile_id: uuid.UUID, reason: str) -> EmployeeFaceProfile:
    profile = FaceProfileRepository(db).get_or_404(profile_id)
    if profile.status == FaceProfileStatus.REVOKED:
        raise ConflictError("Face profile already revoked")
    profile.status = FaceProfileStatus.REVOKED
    profile.revoked_at = utcnow()
    profile.revoked_reason = reason
    # Remove the pointer so it can no longer be distributed to the AI engine.
    profile.reference_encrypted = None
    audit_service.record(db, ctx, "biometric.revoke", "employee_face_profile", profile.id,
                         {"employee_id": profile.employee_id})
    db.commit()
    return profile


def complete_enrollment(
    db: Session, ctx: RequestContext, profile_id: uuid.UUID, result: EnrollmentResult
) -> EmployeeFaceProfile:
    """Called by the AI engine once enrolment finished (or failed)."""
    profile = FaceProfileRepository(db).get_or_404(profile_id)
    if profile.status != FaceProfileStatus.PENDING:
        raise ConflictError(f"Profile is {profile.status}, expected PENDING")
    if result.success:
        if not result.reference:
            raise ValidationFailed("reference is required on successful enrolment")
        profile.status = FaceProfileStatus.ENROLLED
        profile.reference_encrypted = encrypt_value(result.reference)
        profile.enrolled_at = utcnow()
        profile.model_name = result.model_name
        profile.model_version = result.model_version
        profile.quality_score = result.quality_score
        profile.sample_count = result.sample_count
    else:
        profile.status = FaceProfileStatus.FAILED
        profile.failure_reason = result.failure_reason or "unspecified"
    audit_service.record(db, ctx, "biometric.enrollment_result", "employee_face_profile", profile.id,
                         {"success": result.success})
    db.commit()
    return profile


def has_enrolled_profile(db: Session, employee_id: uuid.UUID) -> bool:
    return db.scalar(
        select(EmployeeFaceProfile.id).where(
            EmployeeFaceProfile.employee_id == employee_id,
            EmployeeFaceProfile.status == FaceProfileStatus.ENROLLED,
        )
    ) is not None
