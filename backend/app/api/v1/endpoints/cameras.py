"""Zone and camera management."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy import select

from app.api.deps import DbSession, Pagination, require
from app.core.permissions import Perm
from app.models import Camera, Zone
from app.models.enums import CameraStatus, CameraType, ZoneType
from app.repositories.base import paginate
from app.repositories.repositories import CameraRepository, ZoneRepository
from app.schemas.camera import (
    CameraCreate,
    CameraHealthUpdate,
    CameraOut,
    CameraUpdate,
    ZoneCreate,
    ZoneOut,
    ZoneUpdate,
)
from app.schemas.common import Page
from app.services import camera_service
from app.services.context import RequestContext

router = APIRouter()

ZoneRead = Annotated[RequestContext, Depends(require(Perm.ZONES_READ))]
ZoneWrite = Annotated[RequestContext, Depends(require(Perm.ZONES_WRITE))]
CamRead = Annotated[RequestContext, Depends(require(Perm.CAMERAS_READ))]
CamWrite = Annotated[RequestContext, Depends(require(Perm.CAMERAS_WRITE))]


# ---------------------------------------------------------------- zones


@router.get("/zones", response_model=list[ZoneOut], tags=["Zones"], summary="List zones")
def list_zones(db: DbSession, _: ZoneRead, zone_type: ZoneType | None = None, include_inactive: bool = False):
    stmt = select(Zone).order_by(Zone.name)
    if zone_type:
        stmt = stmt.where(Zone.zone_type == zone_type)
    if not include_inactive:
        stmt = stmt.where(Zone.is_active.is_(True))
    return list(db.scalars(stmt))


@router.get("/zones/types", response_model=list[str], tags=["Zones"], summary="Available zone types")
def zone_types(_: ZoneRead):
    return [z.value for z in ZoneType]


@router.post("/zones", response_model=ZoneOut, status_code=status.HTTP_201_CREATED, tags=["Zones"],
             summary="Create zone")
def create_zone(body: ZoneCreate, db: DbSession, ctx: ZoneWrite):
    return camera_service.create_zone(db, ctx, body)


@router.get("/zones/{zone_id}", response_model=ZoneOut, tags=["Zones"], summary="Get zone")
def get_zone(zone_id: uuid.UUID, db: DbSession, _: ZoneRead):
    return ZoneRepository(db).get_or_404(zone_id)


@router.patch("/zones/{zone_id}", response_model=ZoneOut, tags=["Zones"], summary="Update / deactivate zone")
def update_zone(zone_id: uuid.UUID, body: ZoneUpdate, db: DbSession, ctx: ZoneWrite):
    return camera_service.update_zone(db, ctx, zone_id, body)


# ---------------------------------------------------------------- cameras


@router.get("/cameras", response_model=Page[CameraOut], tags=["Cameras"], summary="List cameras")
def list_cameras(
    db: DbSession, _: CamRead, pg: Pagination,
    camera_type: CameraType | None = None,
    connection_status: CameraStatus | None = None,
    zone_id: uuid.UUID | None = None,
    is_enabled: bool | None = None,
):
    stmt = select(Camera).order_by(Camera.name)
    if camera_type:
        stmt = stmt.where(Camera.camera_type == camera_type)
    if connection_status:
        stmt = stmt.where(Camera.connection_status == connection_status)
    if zone_id:
        stmt = stmt.where(Camera.zone_id == zone_id)
    if is_enabled is not None:
        stmt = stmt.where(Camera.is_enabled == is_enabled)
    items, total, pages = paginate(db, stmt, pg)
    return Page(items=[CameraOut.from_model(c) for c in items], total=total, page=pg.page,
                page_size=pg.page_size, pages=pages)


@router.post("/cameras", response_model=CameraOut, status_code=status.HTTP_201_CREATED, tags=["Cameras"],
             summary="Register an IP camera or webcam test device")
def create_camera(body: CameraCreate, db: DbSession, ctx: CamWrite):
    """`rtsp_password` is write-only: stored encrypted and never returned (see `has_rtsp_password`)."""
    return CameraOut.from_model(camera_service.create_camera(db, ctx, body))


@router.get("/cameras/{camera_id}", response_model=CameraOut, tags=["Cameras"], summary="Get camera")
def get_camera(camera_id: uuid.UUID, db: DbSession, _: CamRead):
    return CameraOut.from_model(CameraRepository(db).get_or_404(camera_id))


@router.patch("/cameras/{camera_id}", response_model=CameraOut, tags=["Cameras"],
              summary="Update camera configuration")
def update_camera(camera_id: uuid.UUID, body: CameraUpdate, db: DbSession, ctx: CamWrite):
    """Configuration changes bump `config_version` so the AI engine can reload."""
    return CameraOut.from_model(camera_service.update_camera(db, ctx, camera_id, body))


@router.post("/cameras/{camera_id}/enable", response_model=CameraOut, tags=["Cameras"], summary="Enable camera")
def enable_camera(camera_id: uuid.UUID, db: DbSession, ctx: CamWrite):
    return CameraOut.from_model(camera_service.set_camera_enabled(db, ctx, camera_id, True))


@router.post("/cameras/{camera_id}/disable", response_model=CameraOut, tags=["Cameras"], summary="Disable camera")
def disable_camera(camera_id: uuid.UUID, db: DbSession, ctx: CamWrite):
    return CameraOut.from_model(camera_service.set_camera_enabled(db, ctx, camera_id, False))


@router.get("/cameras/{camera_id}/health", response_model=dict, tags=["Cameras"], summary="Camera health")
def camera_health(camera_id: uuid.UUID, db: DbSession, _: CamRead):
    c = CameraRepository(db).get_or_404(camera_id)
    return {
        "camera_id": c.id,
        "connection_status": c.connection_status,
        "is_enabled": c.is_enabled,
        "last_heartbeat_at": c.last_heartbeat_at,
        "last_status_change_at": c.last_status_change_at,
        "last_status_message": c.last_status_message,
        "health_metrics": c.health_metrics,
    }


@router.post("/cameras/{camera_id}/health", response_model=CameraOut, tags=["Cameras"],
             summary="Manually record camera health (e.g. maintenance)")
def manual_health(camera_id: uuid.UUID, body: CameraHealthUpdate, db: DbSession, ctx: CamWrite):
    return CameraOut.from_model(camera_service.record_health(db, ctx, camera_id, body))
