import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.auth import validate_password_strength
from app.schemas.common import ORMModel


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=150)
    password: str = Field(max_length=256)
    role: str = Field(description="Role name, e.g. ADMIN, SUPERVISOR, EMPLOYEE")
    employee_id: uuid.UUID | None = None

    _strength = field_validator("password")(validate_password_strength)


class UserUpdate(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=150)
    role: str | None = None
    employee_id: uuid.UUID | None = None
    is_active: bool | None = None


class AdminPasswordReset(BaseModel):
    new_password: str = Field(max_length=256)

    _strength = field_validator("new_password")(validate_password_strength)


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    employee_id: uuid.UUID | None
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime

    @classmethod
    def from_user(cls, user) -> "UserOut":
        return cls(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role.name,
            employee_id=user.employee_id,
            is_active=user.is_active,
            last_login_at=user.last_login_at,
            created_at=user.created_at,
        )


class RoleUpdate(BaseModel):
    description: str | None = None
    permissions: list[str]


class AuditLogOut(ORMModel):
    id: uuid.UUID
    actor_type: str
    user_id: uuid.UUID | None
    service_client_id: uuid.UUID | None
    action: str
    entity_type: str | None
    entity_id: str | None
    details: dict
    ip_address: str | None
    request_id: str | None
    created_at: datetime
