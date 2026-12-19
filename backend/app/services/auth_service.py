"""Login, token refresh (with rotation), logout and password changes."""

import uuid
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AuthenticationError, ValidationFailed
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models import RevokedToken, User
from app.repositories.repositories import UserRepository
from app.schemas.auth import TokenResponse
from app.services import audit_service
from app.services.context import RequestContext
from app.utils.time import utcnow


def _issue_tokens(user: User) -> TokenResponse:
    access, _, _ = create_access_token(str(user.id), user.role.name)
    refresh, _, _ = create_refresh_token(str(user.id))
    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


def is_revoked(db: Session, jti: str) -> bool:
    return db.get(RevokedToken, jti) is not None


def _revoke(db: Session, payload: dict, user_id: uuid.UUID | None) -> None:
    jti = payload["jti"]
    if db.get(RevokedToken, jti) is None:
        db.add(
            RevokedToken(
                jti=jti,
                user_id=user_id,
                token_type=payload["type"],
                expires_at=datetime.fromtimestamp(payload["exp"], tz=utcnow().tzinfo),
            )
        )


def login(db: Session, ctx: RequestContext, email: str, password: str) -> TokenResponse:
    user = UserRepository(db).by_email(email)
    if user is None:
        verify_password(password, DUMMY_PASSWORD_HASH)  # equalise timing
        audit_service.record(db, ctx, "auth.login_failed", "user", None, {"email": email})
        db.commit()
        raise AuthenticationError("Invalid email or password")
    if not verify_password(password, user.hashed_password):
        audit_service.record(db, ctx, "auth.login_failed", "user", user.id, {"email": email})
        db.commit()
        raise AuthenticationError("Invalid email or password")
    if not user.is_active:
        audit_service.record(db, ctx, "auth.login_blocked_inactive", "user", user.id)
        db.commit()
        raise AuthenticationError("Account is disabled")

    user.last_login_at = utcnow()
    ctx.user = user
    audit_service.record(db, ctx, "auth.login", "user", user.id)
    db.commit()
    return _issue_tokens(user)


def refresh(db: Session, ctx: RequestContext, refresh_token: str) -> TokenResponse:
    try:
        payload = decode_token(refresh_token, "refresh")
    except TokenError as exc:
        raise AuthenticationError(str(exc)) from exc
    if is_revoked(db, payload["jti"]):
        raise AuthenticationError("Refresh token has been revoked")
    user = db.get(User, uuid.UUID(payload["sub"]))
    if user is None or not user.is_active:
        raise AuthenticationError("Account is disabled")
    # Rotation: a refresh token can be used only once.
    _revoke(db, payload, user.id)
    ctx.user = user
    audit_service.record(db, ctx, "auth.refresh", "user", user.id)
    db.commit()
    return _issue_tokens(user)


def logout(db: Session, ctx: RequestContext, access_payload: dict, refresh_token: str | None) -> None:
    user_id = ctx.user.id if ctx.user else None
    _revoke(db, access_payload, user_id)
    if refresh_token:
        try:
            refresh_payload = decode_token(refresh_token, "refresh")
            if refresh_payload["sub"] == access_payload["sub"]:
                _revoke(db, refresh_payload, user_id)
        except TokenError:
            pass
    audit_service.record(db, ctx, "auth.logout", "user", user_id)
    db.commit()


def change_password(db: Session, ctx: RequestContext, current: str, new: str) -> None:
    user = ctx.user
    assert user is not None
    if not verify_password(current, user.hashed_password):
        raise ValidationFailed("Current password is incorrect")
    if current == new:
        raise ValidationFailed("New password must differ from the current password")
    user.hashed_password = hash_password(new)
    audit_service.record(db, ctx, "auth.password_changed", "user", user.id)
    db.commit()


def purge_expired_revocations(db: Session) -> int:
    result = db.execute(delete(RevokedToken).where(RevokedToken.expires_at < utcnow()))
    db.commit()
    return result.rowcount or 0


def active_user_from_access_token(db: Session, token: str) -> tuple[User, dict]:
    try:
        payload = decode_token(token, "access")
    except TokenError as exc:
        raise AuthenticationError(str(exc)) from exc
    if is_revoked(db, payload["jti"]):
        raise AuthenticationError("Token has been revoked")
    try:
        user_id = uuid.UUID(payload["sub"])
    except ValueError as exc:
        raise AuthenticationError("Invalid token") from exc
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_active:
        raise AuthenticationError("Account is disabled")
    return user, payload
