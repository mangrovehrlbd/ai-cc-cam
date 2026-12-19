import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.common import ORMModel


def validate_password_strength(value: str) -> str:
    if len(value) < 10:
        raise ValueError("password must be at least 10 characters")
    checks = [
        any(c.islower() for c in value),
        any(c.isupper() for c in value),
        any(c.isdigit() for c in value),
        any(not c.isalnum() for c in value),
    ]
    if sum(checks) < 3:
        raise ValueError(
            "password must contain at least three of: lowercase, uppercase, digit, symbol"
        )
    return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(max_length=256)

    _strength = field_validator("new_password")(validate_password_strength)


class RoleOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str | None
    permissions: list[str]
    is_system: bool


class CurrentUserOut(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    permissions: list[str]
    employee_id: uuid.UUID | None
    is_active: bool
    last_login_at: datetime | None
