import uuid
from datetime import date, datetime

from pydantic import BaseModel, EmailStr, Field

from app.models.enums import EmployeeStatus, FaceProfileStatus, PresenceStatus
from app.schemas.common import ORMModel


# ---------------- Departments ----------------
class DepartmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9_\-]+$")
    description: str | None = None


class DepartmentUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    code: str | None = Field(None, min_length=1, max_length=30, pattern=r"^[A-Za-z0-9_\-]+$")
    description: str | None = None
    is_active: bool | None = None


class DepartmentOut(ORMModel):
    id: uuid.UUID
    name: str
    code: str
    description: str | None
    is_active: bool
    created_at: datetime


# ---------------- Employees ----------------
class EmployeeBase(BaseModel):
    full_name: str = Field(min_length=1, max_length=150)
    department_id: uuid.UUID | None = None
    designation: str | None = Field(None, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=40, pattern=r"^[0-9+\-() ]{3,40}$")
    address: str | None = Field(None, max_length=1000)
    joined_on: date | None = None
    designated_zone_id: uuid.UUID | None = None


class EmployeeCreate(EmployeeBase):
    employee_code: str = Field(min_length=1, max_length=50, pattern=r"^[A-Za-z0-9_\-./]+$")


class EmployeeUpdate(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=150)
    department_id: uuid.UUID | None = None
    designation: str | None = Field(None, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=40, pattern=r"^[0-9+\-() ]{3,40}$")
    address: str | None = Field(None, max_length=1000)
    joined_on: date | None = None
    designated_zone_id: uuid.UUID | None = None
    status: EmployeeStatus | None = None


class DepartmentBrief(ORMModel):
    id: uuid.UUID
    name: str
    code: str


class EmployeeOut(ORMModel):
    id: uuid.UUID
    employee_code: str
    full_name: str
    department_id: uuid.UUID | None
    department: DepartmentBrief | None
    designation: str | None
    email: str | None
    phone: str | None
    address: str | None
    joined_on: date | None
    designated_zone_id: uuid.UUID | None
    status: EmployeeStatus
    has_profile_photo: bool
    presence_status: PresenceStatus
    presence_updated_at: datetime | None
    current_zone_id: uuid.UUID | None
    last_seen_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, e) -> "EmployeeOut":
        data = {k: getattr(e, k) for k in cls.model_fields if k != "has_profile_photo"}
        return cls(**data, has_profile_photo=bool(e.profile_photo_path))


class EmployeeBrief(ORMModel):
    id: uuid.UUID
    employee_code: str
    full_name: str


# ---------------- Face enrolment ----------------
class FaceEnrollmentRequest(BaseModel):
    """Start the explicit enrolment workflow. Consent must be affirmatively recorded."""

    consent_obtained: bool = Field(description="Must be true: written consent obtained from employee")
    consent_document_ref: str | None = Field(
        None, max_length=500, description="Reference to the signed consent record"
    )
    notes: str | None = Field(None, max_length=1000)


class FaceProfileRevoke(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class FaceProfileOut(ORMModel):
    id: uuid.UUID
    employee_id: uuid.UUID
    status: FaceProfileStatus
    consent_obtained: bool
    consent_recorded_at: datetime
    consent_recorded_by_id: uuid.UUID | None
    consent_document_ref: str | None
    has_reference: bool
    model_name: str | None
    model_version: str | None
    quality_score: float | None
    sample_count: int | None
    enrolled_at: datetime | None
    revoked_at: datetime | None
    revoked_reason: str | None
    failure_reason: str | None
    notes: str | None
    created_at: datetime

    @classmethod
    def from_model(cls, p) -> "FaceProfileOut":
        data = {k: getattr(p, k) for k in cls.model_fields if k != "has_reference"}
        return cls(**data, has_reference=bool(p.reference_encrypted))
