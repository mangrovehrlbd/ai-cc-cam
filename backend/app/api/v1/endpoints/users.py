"""User, role and audit-log administration."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select

from app.api.deps import DbSession, Pagination, require
from app.core.permissions import ALL_PERMISSIONS, Perm
from app.models import AuditLog
from app.repositories.base import paginate
from app.repositories.repositories import UserRepository
from app.schemas.auth import RoleOut
from app.schemas.common import Message, Page
from app.schemas.user import AdminPasswordReset, AuditLogOut, RoleUpdate, UserCreate, UserOut, UserUpdate
from app.services import user_service
from app.services.context import RequestContext

router = APIRouter(tags=["Users & Roles"])

UsersAdmin = Annotated[RequestContext, Depends(require(Perm.USERS_MANAGE))]


@router.get("/users", response_model=Page[UserOut], summary="List users")
def list_users(
    db: DbSession, _: UsersAdmin, pg: Pagination,
    q: Annotated[str | None, Query(max_length=100)] = None,
    role: str | None = None,
    is_active: bool | None = None,
):
    items, total, pages = paginate(db, UserRepository(db).search(q, role, is_active), pg)
    return Page(items=[UserOut.from_user(u) for u in items], total=total, page=pg.page,
                page_size=pg.page_size, pages=pages)


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED, summary="Create user")
def create_user(body: UserCreate, db: DbSession, ctx: UsersAdmin):
    return UserOut.from_user(user_service.create_user(db, ctx, body))


@router.get("/users/{user_id}", response_model=UserOut, summary="Get user")
def get_user(user_id: uuid.UUID, db: DbSession, _: UsersAdmin):
    return UserOut.from_user(UserRepository(db).get_or_404(user_id))


@router.patch("/users/{user_id}", response_model=UserOut, summary="Update user (role, status, employee link)")
def update_user(user_id: uuid.UUID, body: UserUpdate, db: DbSession, ctx: UsersAdmin):
    return UserOut.from_user(user_service.update_user(db, ctx, user_id, body))


@router.post("/users/{user_id}/reset-password", response_model=Message, summary="Reset a user's password")
def reset_password(user_id: uuid.UUID, body: AdminPasswordReset, db: DbSession, ctx: UsersAdmin):
    user_service.reset_password(db, ctx, user_id, body.new_password)
    return Message(message="Password reset")


@router.get("/roles", response_model=list[RoleOut], summary="List roles and their permissions")
def list_roles(db: DbSession, _: Annotated[RequestContext, Depends(require(Perm.ROLES_READ))]):
    return user_service.list_roles(db)


@router.get("/roles/permissions", response_model=list[str], summary="List all permission codes")
def list_permissions(_: Annotated[RequestContext, Depends(require(Perm.ROLES_READ))]):
    return ALL_PERMISSIONS


@router.put("/roles/{role_id}", response_model=RoleOut, summary="Update a role's permissions")
def update_role(role_id: uuid.UUID, body: RoleUpdate, db: DbSession, ctx: UsersAdmin):
    return user_service.update_role(db, ctx, role_id, body.description, body.permissions)


@router.get("/audit-logs", response_model=Page[AuditLogOut], summary="Search the audit log")
def audit_logs(
    db: DbSession, _: Annotated[RequestContext, Depends(require(Perm.AUDIT_READ))], pg: Pagination,
    user_id: uuid.UUID | None = None,
    action: Annotated[str | None, Query(max_length=100)] = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
):
    stmt = select(AuditLog)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if start:
        stmt = stmt.where(AuditLog.created_at >= start)
    if end:
        stmt = stmt.where(AuditLog.created_at < end)
    items, total, pages = paginate(db, stmt.order_by(AuditLog.created_at.desc()), pg)
    return Page(items=items, total=total, page=pg.page, page_size=pg.page_size, pages=pages)
