"""Machine-client (AI engine) API keys and processing status."""

import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError
from app.core.security import generate_api_key, hash_api_key
from app.models import ServiceClient
from app.repositories.repositories import ServiceClientRepository
from app.schemas.service import ProcessingStatusOut, ProcessingStatusReport
from app.services import audit_service
from app.services.context import RequestContext
from app.utils.time import utcnow

STATUS_STALE_AFTER = timedelta(minutes=5)


def create(db: Session, ctx: RequestContext, name: str) -> tuple[ServiceClient, str]:
    if db.scalar(select(ServiceClient).where(ServiceClient.name == name)):
        raise ConflictError("A service client with this name already exists")
    raw, prefix, key_hash = generate_api_key()
    client = ServiceClient(name=name, key_prefix=prefix, key_hash=key_hash)
    ServiceClientRepository(db).add(client)
    audit_service.record(db, ctx, "service_client.create", "service_client", client.id, {"name": name})
    db.commit()
    return client, raw


def rotate(db: Session, ctx: RequestContext, client_id: uuid.UUID) -> tuple[ServiceClient, str]:
    client = ServiceClientRepository(db).get_or_404(client_id)
    raw, prefix, key_hash = generate_api_key()
    client.key_prefix, client.key_hash = prefix, key_hash
    audit_service.record(db, ctx, "service_client.rotate", "service_client", client.id)
    db.commit()
    return client, raw


def set_active(db: Session, ctx: RequestContext, client_id: uuid.UUID, active: bool) -> ServiceClient:
    client = ServiceClientRepository(db).get_or_404(client_id)
    client.is_active = active
    audit_service.record(db, ctx, "service_client.activate" if active else "service_client.deactivate",
                         "service_client", client.id)
    db.commit()
    return client


def authenticate(db: Session, raw_key: str) -> ServiceClient | None:
    if not raw_key or len(raw_key) > 200:
        return None
    client = ServiceClientRepository(db).by_key_hash(hash_api_key(raw_key))
    if client is not None:
        now = utcnow()
        if client.last_seen_at is None or now - client.last_seen_at > timedelta(seconds=30):
            client.last_seen_at = now
            db.commit()
    return client


def report_status(db: Session, client: ServiceClient, report: ProcessingStatusReport) -> ServiceClient:
    client.last_status = report.model_dump(mode="json")
    client.last_status_at = utcnow()
    client.last_seen_at = client.last_status_at
    db.commit()
    return client


def processing_status(db: Session) -> list[ProcessingStatusOut]:
    now = utcnow()
    return [
        ProcessingStatusOut(
            service_client_id=c.id,
            name=c.name,
            is_active=c.is_active,
            last_seen_at=c.last_seen_at,
            last_status_at=c.last_status_at,
            is_stale=c.last_status_at is None or now - c.last_status_at > STATUS_STALE_AFTER,
            status=c.last_status,
        )
        for c in db.scalars(select(ServiceClient).order_by(ServiceClient.name))
    ]
