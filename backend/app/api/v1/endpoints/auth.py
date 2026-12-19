"""Authentication endpoints."""

from datetime import date

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select

from app.api.deps import CurrentContext, DbSession, base_context
from app.core.rate_limit import rate_limit
from app.schemas.auth import (
    ChangePasswordRequest,
    CurrentUserOut,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    TokenResponse,
)
from app.core.exceptions import ValidationFailed
from app.models import MovementSession
from app.schemas.common import Message
from app.schemas.event import OwnMovementOut
from app.utils.time import range_bounds
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit("login", "RATE_LIMIT_LOGIN_PER_MINUTE"))],
    summary="Log in with email and password",
)
def login(body: LoginRequest, request: Request, db: DbSession):
    """Returns a short-lived access token and a single-use refresh token."""
    return auth_service.login(db, base_context(request), body.email, body.password)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit("refresh", "RATE_LIMIT_LOGIN_PER_MINUTE"))],
    summary="Exchange a refresh token for new tokens (rotation)",
)
def refresh(body: RefreshRequest, request: Request, db: DbSession):
    return auth_service.refresh(db, base_context(request), body.refresh_token)


@router.post("/logout", response_model=Message, status_code=status.HTTP_200_OK,
             summary="Revoke the current access token (and optional refresh token)")
def logout(body: LogoutRequest, request: Request, ctx: CurrentContext, db: DbSession):
    auth_service.logout(db, ctx, request.state.token_payload, body.refresh_token)
    return Message(message="Logged out")


@router.get("/me", response_model=CurrentUserOut, summary="Current user profile and permissions")
def me(ctx: CurrentContext):
    u = ctx.user
    return CurrentUserOut(
        id=u.id, email=u.email, full_name=u.full_name, role=u.role.name,
        permissions=sorted(ctx.permissions), employee_id=u.employee_id,
        is_active=u.is_active, last_login_at=u.last_login_at,
    )


@router.get("/me/movements", response_model=list[OwnMovementOut], summary="Own movement sessions (employee self-service)")
def my_movements(ctx: CurrentContext, db: DbSession, start_date: date, end_date: date):
    """Movement sessions of the employee linked to the current user, at most 31 days. Returns only the
    caller's own records, without camera, evidence or AI detection details."""
    if end_date < start_date or (end_date - start_date).days > 31:
        raise ValidationFailed("Date range must be valid and at most 31 days")
    if ctx.user.employee_id is None:
        return []
    ws, we = range_bounds(start_date, end_date)
    rows = db.scalars(
        select(MovementSession).where(
            MovementSession.employee_id == ctx.user.employee_id,
            ((MovementSession.started_at >= ws) & (MovementSession.started_at < we))
            | ((MovementSession.started_at.is_(None)) & (MovementSession.ended_at >= ws)
               & (MovementSession.ended_at < we)),
        ).order_by(MovementSession.started_at.desc())
    ).all()
    return [
        OwnMovementOut(id=s.id, session_type=s.session_type, zone_name=s.zone.name if s.zone else None,
                       started_at=s.started_at, ended_at=s.ended_at, duration_seconds=s.duration_seconds,
                       status=s.status, source=s.source, is_corrected=s.is_corrected)
        for s in rows
    ]


@router.post("/change-password", response_model=Message, summary="Change own password")
def change_password(body: ChangePasswordRequest, ctx: CurrentContext, db: DbSession):
    auth_service.change_password(db, ctx, body.current_password, body.new_password)
    return Message(message="Password changed")
