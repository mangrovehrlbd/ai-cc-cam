"""System settings (thresholds, retention), AI service clients and maintenance jobs."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import DbSession, require
from app.core.permissions import Perm
from sqlalchemy import select

from app.models import ServiceClient
from app.schemas.alert import SettingOut, SettingsUpdate
from app.schemas.service import (
    ProcessingStatusOut,
    ServiceClientCreate,
    ServiceClientCreated,
    ServiceClientOut,
)
from app.services import audit_service, monitoring_service, service_client_service
from app.services import settings_service as settings_svc
from app.services.context import RequestContext

router = APIRouter(tags=["Administration"])

SettingsManage = Annotated[RequestContext, Depends(require(Perm.SETTINGS_MANAGE))]
ClientsManage = Annotated[RequestContext, Depends(require(Perm.SERVICE_CLIENTS_MANAGE))]


@router.get("/settings", response_model=list[SettingOut], summary="Alert thresholds & retention settings")
def get_settings(db: DbSession, _: Annotated[RequestContext, Depends(require(Perm.SETTINGS_READ))]):
    return settings_svc.list_settings(db)


@router.patch("/settings", response_model=list[SettingOut], summary="Update thresholds (validated)")
def update_settings(body: SettingsUpdate, db: DbSession, ctx: SettingsManage):
    return settings_svc.update_settings(db, ctx, body.values)


@router.post("/maintenance/run-checks", response_model=dict, summary="Run periodic monitoring checks now")
def run_checks(db: DbSession, ctx: SettingsManage):
    result = monitoring_service.run_checks(db)
    audit_service.record(db, ctx, "maintenance.run_checks", details=result)
    db.commit()
    return result


@router.post("/maintenance/purge", response_model=dict, summary="Apply data-retention policy now")
def purge(db: DbSession, ctx: SettingsManage):
    result = monitoring_service.purge_expired_data(db)
    audit_service.record(db, ctx, "maintenance.purge", details=result)
    db.commit()
    return result


# ---------------------------------------------------------------- AI service clients


@router.get("/service-clients", response_model=list[ServiceClientOut], tags=["AI Service"],
            summary="List AI engine / machine clients")
def list_clients(db: DbSession, _: ClientsManage):
    return list(db.scalars(select(ServiceClient).order_by(ServiceClient.name)))


@router.post("/service-clients", response_model=ServiceClientCreated, status_code=status.HTTP_201_CREATED,
             tags=["AI Service"], summary="Create a client and API key (key shown once)")
def create_client(body: ServiceClientCreate, db: DbSession, ctx: ClientsManage):
    client, key = service_client_service.create(db, ctx, body.name)
    return ServiceClientCreated(**ServiceClientOut.model_validate(client).model_dump(), api_key=key)


@router.post("/service-clients/{client_id}/rotate-key", response_model=ServiceClientCreated,
             tags=["AI Service"], summary="Rotate a client's API key")
def rotate_client(client_id: uuid.UUID, db: DbSession, ctx: ClientsManage):
    client, key = service_client_service.rotate(db, ctx, client_id)
    return ServiceClientCreated(**ServiceClientOut.model_validate(client).model_dump(), api_key=key)


@router.post("/service-clients/{client_id}/deactivate", response_model=ServiceClientOut, tags=["AI Service"],
             summary="Deactivate a client")
def deactivate_client(client_id: uuid.UUID, db: DbSession, ctx: ClientsManage):
    return service_client_service.set_active(db, ctx, client_id, False)


@router.post("/service-clients/{client_id}/activate", response_model=ServiceClientOut, tags=["AI Service"],
             summary="Re-activate a client")
def activate_client(client_id: uuid.UUID, db: DbSession, ctx: ClientsManage):
    return service_client_service.set_active(db, ctx, client_id, True)


@router.get("/ai-service/status", response_model=list[ProcessingStatusOut], tags=["AI Service"],
            summary="Processing status last reported by each AI engine")
def ai_status(db: DbSession, _: Annotated[RequestContext, Depends(require(Perm.CAMERAS_READ))]):
    return service_client_service.processing_status(db)
