import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.enums import CameraDirection, CameraStatus, CameraType, ZoneType
from app.schemas.common import ORMModel


# ---------------- Zones ----------------
class ZoneCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    zone_type: ZoneType
    description: str | None = Field(None, max_length=1000)
    max_dwell_minutes: int | None = Field(None, ge=1, le=24 * 60)
    is_restricted: bool = False


class ZoneUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    zone_type: ZoneType | None = None
    description: str | None = Field(None, max_length=1000)
    max_dwell_minutes: int | None = Field(None, ge=1, le=24 * 60)
    is_restricted: bool | None = None
    is_active: bool | None = None


class ZoneOut(ORMModel):
    id: uuid.UUID
    name: str
    zone_type: ZoneType
    description: str | None
    max_dwell_minutes: int | None
    is_restricted: bool
    is_active: bool
    created_at: datetime


class ZoneBrief(ORMModel):
    id: uuid.UUID
    name: str
    zone_type: ZoneType


# ---------------- Camera geometry (normalised 0..1 image coordinates) ----------------
Coord = Annotated[float, Field(ge=0.0, le=1.0)]
Point = tuple[Coord, Coord]


class ZoneRegion(BaseModel):
    """Polygon in the camera image that belongs to a configured zone."""

    zone_id: uuid.UUID
    polygon: list[Point] = Field(min_length=3, max_length=64)


class CrossingLine(BaseModel):
    """Virtual line at a gate. Crossing towards `entry_side` = ENTRY, away from it = EXIT.

    `entry_side` is the side of the directed line start→end (as seen in the image,
    y axis pointing down) that is *inside* the premises.
    """

    line_id: str = Field(min_length=1, max_length=50, pattern=r"^[A-Za-z0-9_\-]+$")
    name: str | None = Field(None, max_length=100)
    start: Point
    end: Point
    entry_side: Literal["left", "right"]
    zone_id: uuid.UUID | None = Field(None, description="Zone reported with the crossing event")

    @model_validator(mode="after")
    def _non_degenerate(self) -> "CrossingLine":
        if abs(self.start[0] - self.end[0]) + abs(self.start[1] - self.end[1]) < 0.02:
            raise ValueError("line start and end must be distinct")
        return self


def _unique_lines(lines: list[CrossingLine] | None) -> list[CrossingLine] | None:
    if lines is not None:
        ids = [line.line_id for line in lines]
        if len(ids) != len(set(ids)):
            raise ValueError("line_id values must be unique per camera")
    return lines


# ---------------- Cameras ----------------
class OnvifMetadata(BaseModel):
    manufacturer: str | None = None
    model: str | None = None
    firmware_version: str | None = None
    serial_number: str | None = None
    profiles: list[str] = []
    ptz_supported: bool | None = None
    extra: dict[str, Any] = {}


class CameraBase(BaseModel):
    location: str | None = Field(None, max_length=255)
    source_identifier: str | None = Field(
        None, max_length=255, description="Webcam index ('0'), device path or stream identifier"
    )
    zone_id: uuid.UUID | None = None
    direction: CameraDirection = CameraDirection.NONE
    rtsp_host: str | None = Field(None, max_length=255, pattern=r"^[A-Za-z0-9.\-:\[\]]+$")
    rtsp_port: int | None = Field(None, ge=1, le=65535)
    rtsp_path: str | None = Field(None, max_length=500)
    rtsp_username: str | None = Field(None, max_length=120)
    onvif_supported: bool = False
    onvif_metadata: OnvifMetadata | None = None
    processing_config: dict[str, Any] = Field(default_factory=dict)
    zone_regions: list[ZoneRegion] = Field(default_factory=list, max_length=32)
    crossing_lines: list[CrossingLine] = Field(default_factory=list, max_length=8)
    is_enabled: bool = True
    is_test_device: bool = False

    _lines = field_validator("crossing_lines")(_unique_lines)


class CameraCreate(CameraBase):
    name: str = Field(min_length=1, max_length=120)
    camera_type: CameraType
    # Write-only: encrypted at rest and never returned.
    rtsp_password: str | None = Field(None, max_length=255)

    @model_validator(mode="after")
    def _check_source(self) -> "CameraCreate":
        if self.camera_type == CameraType.IP_CAMERA and not self.rtsp_host:
            raise ValueError("rtsp_host is required for IP cameras")
        if self.camera_type == CameraType.WEBCAM and not self.source_identifier:
            raise ValueError("source_identifier is required for webcam test devices")
        return self


class CameraUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    camera_type: CameraType | None = None
    location: str | None = Field(None, max_length=255)
    source_identifier: str | None = Field(None, max_length=255)
    zone_id: uuid.UUID | None = None
    direction: CameraDirection | None = None
    rtsp_host: str | None = Field(None, max_length=255, pattern=r"^[A-Za-z0-9.\-:\[\]]+$")
    rtsp_port: int | None = Field(None, ge=1, le=65535)
    rtsp_path: str | None = Field(None, max_length=500)
    rtsp_username: str | None = Field(None, max_length=120)
    rtsp_password: str | None = Field(
        None, max_length=255, description="Set a new password; send empty string to clear"
    )
    onvif_supported: bool | None = None
    onvif_metadata: OnvifMetadata | None = None
    processing_config: dict[str, Any] | None = None
    zone_regions: list[ZoneRegion] | None = Field(None, max_length=32)
    crossing_lines: list[CrossingLine] | None = Field(None, max_length=8)
    is_enabled: bool | None = None
    is_test_device: bool | None = None

    _lines = field_validator("crossing_lines")(_unique_lines)


class CameraOut(ORMModel):
    id: uuid.UUID
    name: str
    location: str | None
    camera_type: CameraType
    source_identifier: str | None
    zone_id: uuid.UUID | None
    zone: ZoneBrief | None
    direction: CameraDirection
    rtsp_host: str | None
    rtsp_port: int | None
    rtsp_path: str | None
    rtsp_username: str | None
    has_rtsp_password: bool
    onvif_supported: bool
    onvif_metadata: dict | None
    processing_config: dict
    zone_regions: list[dict]
    crossing_lines: list[dict]
    config_version: int
    is_enabled: bool
    is_test_device: bool
    connection_status: CameraStatus
    last_heartbeat_at: datetime | None
    last_status_change_at: datetime | None
    last_status_message: str | None
    health_metrics: dict | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, c) -> "CameraOut":
        data = {k: getattr(c, k) for k in cls.model_fields if k != "has_rtsp_password"}
        return cls(**data, has_rtsp_password=bool(c.rtsp_password_encrypted))


class CameraHealthUpdate(BaseModel):
    """Heartbeat / health report pushed by the AI engine."""

    status: CameraStatus
    message: str | None = Field(None, max_length=500)
    fps: float | None = Field(None, ge=0)
    latency_ms: float | None = Field(None, ge=0)
    frames_dropped: int | None = Field(None, ge=0)
    resolution: str | None = Field(None, max_length=30)
    extra: dict[str, Any] = Field(default_factory=dict)


class CameraInternalConfig(BaseModel):
    """Camera configuration delivered to the authenticated AI engine only."""

    id: uuid.UUID
    name: str
    camera_type: CameraType
    source_identifier: str | None
    stream_url: str | None = Field(description="Full RTSP URL incl. credentials (internal only)")
    zone_id: uuid.UUID | None
    zone_type: ZoneType | None
    direction: CameraDirection
    onvif_supported: bool
    processing_config: dict
    zone_regions: list[dict] = Field(
        description="[{zone_id, zone_name, zone_type, polygon}] in normalised coordinates")
    crossing_lines: list[dict]
    config_version: int
    is_test_device: bool


class InternalZone(BaseModel):
    id: uuid.UUID
    name: str
    zone_type: ZoneType
    is_restricted: bool
    max_dwell_minutes: int | None
