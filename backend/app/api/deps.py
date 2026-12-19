"""FastAPI dependencies: DB session, authentication, RBAC and service authentication."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Header, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AuthenticationError, PermissionDenied, RateLimitExceeded
from app.core.permissions import ALL_PERMISSIONS
from app.core.rate_limit import client_ip, limiter
from app.database.session import get_db
from app.models.enums import RoleName
from app.schemas.common import PageParams
from app.services import auth_service, service_client_service
from app.services.context import RequestContext

DbSession = Annotated[Session, Depends(get_db)]

bearer_scheme = HTTPBearer(auto_error=False, description="JWT access token")


def base_context(request: Request) -> RequestContext:
    return RequestContext(
        ip_address=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        request_id=getattr(request.state, "request_id", None),
    )


def permissions_for(user) -> set[str]:
    if user.role.name == RoleName.ADMIN:
        return set(ALL_PERMISSIONS)
    return set(user.role.permissions or [])


def get_current_context(
    request: Request,
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> RequestContext:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Not authenticated")
    user, payload = auth_service.active_user_from_access_token(db, credentials.credentials)
    request.state.token_payload = payload
    ctx = base_context(request)
    ctx.user = user
    ctx.permissions = permissions_for(user)
    return ctx


CurrentContext = Annotated[RequestContext, Depends(get_current_context)]


def require(*perms: str) -> Callable[..., RequestContext]:
    """Require ALL of the given permissions."""

    def _dep(ctx: CurrentContext) -> RequestContext:
        missing = [p for p in perms if p not in ctx.permissions]
        if missing:
            raise PermissionDenied("You do not have permission to perform this action",
                                   details={"required": missing})
        return ctx

    return _dep


def require_any(*perms: str) -> Callable[..., RequestContext]:
    """Require at least ONE of the given permissions."""

    def _dep(ctx: CurrentContext) -> RequestContext:
        if not any(p in ctx.permissions for p in perms):
            raise PermissionDenied("You do not have permission to perform this action",
                                   details={"required_any": list(perms)})
        return ctx

    return _dep


def get_service_context(
    request: Request,
    db: DbSession,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key", description="AI engine API key")] = None,
) -> RequestContext:
    """Authenticate machine clients (the AI engine) via API key."""
    if not x_api_key:
        raise AuthenticationError("Missing X-API-Key header")
    if settings.RATE_LIMIT_ENABLED and not limiter.hit(
        f"svc:{x_api_key[:12]}:{client_ip(request)}", settings.RATE_LIMIT_INGEST_PER_MINUTE
    ):
        raise RateLimitExceeded("Ingestion rate limit exceeded")
    client = service_client_service.authenticate(db, x_api_key)
    if client is None:
        raise AuthenticationError("Invalid API key")
    ctx = base_context(request)
    ctx.service_client = client
    return ctx


ServiceContext = Annotated[RequestContext, Depends(get_service_context)]


def page_params(
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> PageParams:
    return PageParams(page=page, page_size=page_size)


Pagination = Annotated[PageParams, Depends(page_params)]
