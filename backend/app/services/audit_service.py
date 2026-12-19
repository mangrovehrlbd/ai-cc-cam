"""User/service activity audit logging."""

import logging
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog
from app.services.context import RequestContext

logger = logging.getLogger(__name__)

_SENSITIVE_KEYS = {"password", "rtsp_password", "hashed_password", "api_key", "token", "reference"}


def _scrub(details: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in details.items():
        if any(s in key.lower() for s in _SENSITIVE_KEYS):
            clean[key] = "***"
        elif isinstance(value, dict):
            clean[key] = _scrub(value)
        elif isinstance(value, uuid.UUID):
            clean[key] = str(value)
        else:
            clean[key] = value
    return clean


def record(
    db: Session,
    ctx: RequestContext,
    action: str,
    entity_type: str | None = None,
    entity_id: Any = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Add an audit entry to the current transaction (committed with the business change)."""
    entry = AuditLog(
        actor_type=ctx.actor_type,
        user_id=ctx.user.id if ctx.user else None,
        service_client_id=ctx.service_client.id if ctx.service_client else None,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        details=_scrub(details or {}),
        ip_address=ctx.ip_address,
        user_agent=(ctx.user_agent or "")[:300] or None,
        request_id=ctx.request_id,
    )
    db.add(entry)
    return entry
