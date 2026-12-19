"""Zones, cameras, camera health and AI-engine camera configuration."""

import uuid
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, ValidationFailed
from app.core.security import decrypt_value, encrypt_value
from app.models import Alert, Camera, Zone
from app.models.enums import (
    AlertSeverity,
    AlertStatus,
    AlertType,
    CameraStatus,
    CameraType,
)
from app.repositories.repositories import CameraRepository, ZoneRepository
from app.schemas.camera import (
    CameraCreate,
    CameraHealthUpdate,
    CameraInternalConfig,
    CameraOut,
    CameraUpdate,
    ZoneCreate,
    ZoneUpdate,
)
from app.services import alert_service, audit_service, realtime
from app.services.context import RequestContext
from app.utils.time import utcnow

# ---------------------------------------------------------------- zones


def create_zone(db: Session, ctx: RequestContext, data: ZoneCreate) -> Zone:
    if db.scalar(select(Zone).where(Zone.name == data.name)):
        raise ConflictError("A zone with this name already exists")
    zone = Zone(**data.model_dump())
    ZoneRepository(db).add(zone)
    audit_service.record(db, ctx, "zone.create", "zone", zone.id, {"name": zone.name})
    db.commit()
    return zone


def update_zone(db: Session, ctx: RequestContext, zone_id: uuid.UUID, data: ZoneUpdate) -> Zone:
    zone = ZoneRepository(db).get_or_404(zone_id)
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes and db.scalar(select(Zone).where(Zone.name == changes["name"], Zone.id != zone.id)):
        raise ConflictError("A zone with this name already exists")
    for key, value in changes.items():
        setattr(zone, key, value)
    audit_service.record(db, ctx, "zone.update", "zone", zone.id, {"fields": sorted(changes)})
    db.commit()
    return zone


# ---------------------------------------------------------------- cameras


def _geometry(db: Session, regions, lines) -> tuple[list | None, list | None]:
    """Validate referenced zones and serialise geometry to JSON-safe lists."""
    zone_ids = {r.zone_id for r in regions or []} | {ln.zone_id for ln in lines or [] if ln.zone_id}
    for zone_id in zone_ids:
        zone = db.get(Zone, zone_id)
        if zone is None or not zone.is_active:
            raise ValidationFailed(f"Zone {zone_id} referenced by camera geometry does not exist or is inactive")
    dump = lambda items: None if items is None else [i.model_dump(mode="json") for i in items]  # noqa: E731
    return dump(regions), dump(lines)



def create_camera(db: Session, ctx: RequestContext, data: CameraCreate) -> Camera:
    if db.scalar(select(Camera).where(Camera.name == data.name)):
        raise ConflictError("A camera with this name already exists")
    if data.zone_id:
        ZoneRepository(db).get_or_404(data.zone_id)
    payload = data.model_dump(exclude={"rtsp_password", "zone_regions", "crossing_lines"})
    if data.onvif_metadata is not None:
        payload["onvif_metadata"] = data.onvif_metadata.model_dump()
    payload["zone_regions"], payload["crossing_lines"] = _geometry(db, data.zone_regions, data.crossing_lines)
    camera = Camera(**payload)
    camera.rtsp_password_encrypted = encrypt_value(data.rtsp_password)
    CameraRepository(db).add(camera)
    audit_service.record(db, ctx, "camera.create", "camera", camera.id,
                         {"name": camera.name, "type": camera.camera_type})
    db.commit()
    return camera


_CONFIG_FIELDS = {
    "camera_type", "source_identifier", "zone_id", "direction", "rtsp_host", "rtsp_port",
    "rtsp_path", "rtsp_username", "rtsp_password", "processing_config", "is_enabled",
    "zone_regions", "crossing_lines",
}


def update_camera(db: Session, ctx: RequestContext, camera_id: uuid.UUID, data: CameraUpdate) -> Camera:
    camera = CameraRepository(db).get_or_404(camera_id)
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes and db.scalar(select(Camera).where(Camera.name == changes["name"], Camera.id != camera.id)):
        raise ConflictError("A camera with this name already exists")
    if changes.get("zone_id"):
        ZoneRepository(db).get_or_404(changes["zone_id"])
    if "rtsp_password" in changes:
        pw = changes.pop("rtsp_password")
        camera.rtsp_password_encrypted = encrypt_value(pw) if pw else None
        changed_config = True
    else:
        changed_config = False
    if "onvif_metadata" in changes and data.onvif_metadata is not None:
        changes["onvif_metadata"] = data.onvif_metadata.model_dump()
    if "zone_regions" in changes or "crossing_lines" in changes:
        regions, lines = _geometry(db, data.zone_regions, data.crossing_lines)
        for key, value in (("zone_regions", regions), ("crossing_lines", lines)):
            if key in changes:
                changes[key] = value or []
    for key, value in changes.items():
        setattr(camera, key, value)
    if camera.camera_type == CameraType.IP_CAMERA and not camera.rtsp_host:
        raise ValidationFailed("rtsp_host is required for IP cameras")
    if changed_config or _CONFIG_FIELDS & set(changes):
        camera.config_version += 1
    audit_service.record(db, ctx, "camera.update", "camera", camera.id,
                         {"fields": sorted(data.model_dump(exclude_unset=True).keys())})
    db.commit()
    return camera


def set_camera_enabled(db: Session, ctx: RequestContext, camera_id: uuid.UUID, enabled: bool) -> Camera:
    camera = CameraRepository(db).get_or_404(camera_id)
    camera.is_enabled = enabled
    camera.config_version += 1
    audit_service.record(db, ctx, "camera.enable" if enabled else "camera.disable", "camera", camera.id)
    db.commit()
    return camera


def build_stream_url(camera: Camera) -> str | None:
    """Assemble the RTSP URL including credentials. Internal use only — never log the result."""
    if not camera.rtsp_host:
        return None
    auth = ""
    if camera.rtsp_username:
        auth = quote(camera.rtsp_username, safe="")
        password = decrypt_value(camera.rtsp_password_encrypted)
        if password:
            auth += ":" + quote(password, safe="")
        auth += "@"
    port = f":{camera.rtsp_port}" if camera.rtsp_port else ""
    path = camera.rtsp_path or ""
    if path and not path.startswith("/"):
        path = "/" + path
    return f"rtsp://{auth}{camera.rtsp_host}{port}{path}"


def _enriched_regions(c: Camera, zones: dict) -> list[dict]:
    out = []
    for region in c.zone_regions or []:
        zone = zones.get(str(region.get("zone_id")))
        if zone is None or not zone.is_active:
            continue  # zone deleted/deactivated after configuration
        out.append({**region, "zone_name": zone.name, "zone_type": str(zone.zone_type),
                    "is_restricted": zone.is_restricted})
    return out


def internal_configs(db: Session, only_enabled: bool = True) -> list[CameraInternalConfig]:
    stmt = select(Camera).order_by(Camera.name)
    if only_enabled:
        stmt = stmt.where(Camera.is_enabled.is_(True))
    zones = {str(z.id): z for z in db.scalars(select(Zone))}
    return [
        CameraInternalConfig(
            id=c.id,
            name=c.name,
            camera_type=c.camera_type,
            source_identifier=c.source_identifier,
            stream_url=build_stream_url(c),
            zone_id=c.zone_id,
            zone_type=c.zone.zone_type if c.zone else None,
            direction=c.direction,
            onvif_supported=c.onvif_supported,
            processing_config=c.processing_config or {},
            zone_regions=_enriched_regions(c, zones),
            crossing_lines=list(c.crossing_lines or []),
            config_version=c.config_version,
            is_test_device=c.is_test_device,
        )
        for c in db.scalars(stmt).unique()
    ]


def _set_status(db: Session, camera: Camera, status: CameraStatus, message: str | None) -> bool:
    """Update connection status; returns True when it changed."""
    now = utcnow()
    changed = camera.connection_status != status
    camera.connection_status = status
    camera.last_status_message = message
    if changed:
        camera.last_status_change_at = now
    if status == CameraStatus.OFFLINE and changed:
        alert_service.raise_alert(
            db,
            alert_type=AlertType.CAMERA_DISCONNECTED,
            severity=AlertSeverity.HIGH,
            title=f"Camera '{camera.name}' disconnected",
            message=message or "The camera stopped reporting to the AI engine.",
            camera_id=camera.id,
            zone_id=camera.zone_id,
            dedupe_key=f"CAMERA_DISCONNECTED:{camera.id}:{int(now.timestamp())}",
            details={"camera_name": camera.name},
            commit=False,
        )
    if status == CameraStatus.ONLINE and changed:
        # Auto-resolve open disconnection alerts for this camera.
        for alert in db.scalars(
            select(Alert).where(
                Alert.camera_id == camera.id,
                Alert.alert_type == AlertType.CAMERA_DISCONNECTED,
                Alert.status.in_([AlertStatus.OPEN, AlertStatus.ACKNOWLEDGED]),
            )
        ).unique():
            alert.status = AlertStatus.RESOLVED
            alert.reviewed_at = now
            alert.review_note = "Auto-resolved: camera reconnected"
    return changed


def record_health(db: Session, ctx: RequestContext, camera_id: uuid.UUID, data: CameraHealthUpdate) -> Camera:
    camera = CameraRepository(db).get_or_404(camera_id)
    camera.last_heartbeat_at = utcnow()
    camera.health_metrics = {
        "fps": data.fps,
        "latency_ms": data.latency_ms,
        "frames_dropped": data.frames_dropped,
        "resolution": data.resolution,
        **data.extra,
    }
    if _set_status(db, camera, data.status, data.message):
        queue_camera_status(db, camera)
    db.commit()
    return camera


def queue_camera_status(db: Session, camera: Camera) -> None:
    realtime.queue(db, realtime.CAMERA_STATUS, lambda: CameraOut.from_model(camera).model_dump())


def mark_disconnected(db: Session, camera: Camera, message: str) -> bool:
    """Used by CAMERA_DISCONNECTED events and the heartbeat monitor (no commit)."""
    return _set_status(db, camera, CameraStatus.OFFLINE, message)


def check_stale_heartbeats(db: Session, offline_after_seconds: int) -> list[Camera]:
    from datetime import timedelta

    cutoff = utcnow() - timedelta(seconds=offline_after_seconds)
    stale = list(
        db.scalars(
            select(Camera).where(
                Camera.is_enabled.is_(True),
                Camera.connection_status != CameraStatus.OFFLINE,
                Camera.last_heartbeat_at.is_not(None),
                Camera.last_heartbeat_at < cutoff,
            )
        ).unique()
    )
    for camera in stale:
        mark_disconnected(db, camera, f"No heartbeat for more than {offline_after_seconds} seconds")
        queue_camera_status(db, camera)
    db.commit()
    return stale
