"""User and role administration."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError, ValidationFailed
from app.core.permissions import ALL_PERMISSIONS
from app.core.security import hash_password
from app.models import Role, User
from app.models.enums import RoleName
from app.repositories.repositories import EmployeeRepository, RoleRepository, UserRepository
from app.schemas.user import UserCreate, UserUpdate
from app.services import audit_service
from app.services.context import RequestContext


def _role(db: Session, name: str) -> Role:
    role = RoleRepository(db).by_name(name.upper())
    if role is None:
        raise ValidationFailed(f"Unknown role '{name}'")
    return role


def _check_employee_link(db: Session, employee_id: uuid.UUID | None, user_id: uuid.UUID | None = None):
    if employee_id is None:
        return
    EmployeeRepository(db).get_or_404(employee_id)
    existing = UserRepository(db).by_employee(employee_id)
    if existing is not None and existing.id != user_id:
        raise ConflictError("This employee is already linked to another user account")


def create_user(db: Session, ctx: RequestContext, data: UserCreate) -> User:
    repo = UserRepository(db)
    if repo.by_email(data.email):
        raise ConflictError("A user with this email already exists")
    role = _role(db, data.role)
    if role.name == RoleName.EMPLOYEE and data.employee_id is None:
        raise ValidationFailed("EMPLOYEE users must be linked to an employee record")
    _check_employee_link(db, data.employee_id)
    user = User(
        email=data.email.lower(),
        full_name=data.full_name,
        hashed_password=hash_password(data.password),
        role=role,
        employee_id=data.employee_id,
    )
    repo.add(user)
    audit_service.record(db, ctx, "user.create", "user", user.id,
                         {"email": user.email, "role": role.name})
    db.commit()
    return user


def update_user(db: Session, ctx: RequestContext, user_id: uuid.UUID, data: UserUpdate) -> User:
    user = UserRepository(db).get_or_404(user_id)
    changes = data.model_dump(exclude_unset=True)
    if "role" in changes and changes["role"] is not None:
        new_role = _role(db, changes.pop("role"))
        if ctx.user and user.id == ctx.user.id and new_role.name != user.role.name:
            raise ValidationFailed("You cannot change your own role")
        user.role = new_role
    else:
        changes.pop("role", None)
    if "employee_id" in changes:
        _check_employee_link(db, changes["employee_id"], user.id)
    if changes.get("is_active") is False and ctx.user and user.id == ctx.user.id:
        raise ValidationFailed("You cannot deactivate your own account")
    for key, value in changes.items():
        setattr(user, key, value)
    if user.role.name == RoleName.EMPLOYEE and user.employee_id is None:
        raise ValidationFailed("EMPLOYEE users must be linked to an employee record")
    audit_service.record(db, ctx, "user.update", "user", user.id,
                         {"fields": sorted(data.model_dump(exclude_unset=True).keys())})
    db.commit()
    return user


def reset_password(db: Session, ctx: RequestContext, user_id: uuid.UUID, new_password: str) -> None:
    user = UserRepository(db).get_or_404(user_id)
    user.hashed_password = hash_password(new_password)
    audit_service.record(db, ctx, "user.password_reset", "user", user.id)
    db.commit()


def list_roles(db: Session) -> list[Role]:
    return list(db.scalars(select(Role).order_by(Role.name)))


def update_role(db: Session, ctx: RequestContext, role_id: uuid.UUID, description: str | None,
                permissions: list[str]) -> Role:
    role = db.get(Role, role_id)
    if role is None:
        raise NotFoundError("Role not found")
    if role.name == RoleName.ADMIN:
        raise ValidationFailed("The ADMIN role always has every permission")
    unknown = sorted(set(permissions) - set(ALL_PERMISSIONS))
    if unknown:
        raise ValidationFailed("Unknown permissions", details=unknown)
    before = list(role.permissions)
    role.permissions = sorted(set(permissions))
    if description is not None:
        role.description = description
    audit_service.record(db, ctx, "role.update", "role", role.id,
                         {"name": role.name, "before": before, "after": role.permissions})
    db.commit()
    return role
