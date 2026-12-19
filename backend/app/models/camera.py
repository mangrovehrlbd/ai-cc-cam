import uuid
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum
from app.database.types import JSONType, UTCDateTime
from app.models.enums import CameraDirection, CameraStatus, CameraType, ZoneType


class Zone(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "zones"

    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    zone_type: Mapped[ZoneType] = mapped_column(str_enum(ZoneType, "zone_type"), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # Optional per-zone dwell limit (e.g. break area). Falls back to global setting.
    max_dwell_minutes: Mapped[int | None] = mapped_column(Integer)
    # Presence of an employee in a restricted zone raises an "unexpected movement" indicator.
    is_restricted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    cameras: Mapped[list["Camera"]] = relationship(back_populates="zone")


class Camera(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "cameras"

    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    location: Mapped[str | None] = mapped_column(String(255))
    camera_type: Mapped[CameraType] = mapped_column(
        str_enum(CameraType, "camera_type"), nullable=False
    )
    # Configurable source identifier understood by the AI engine:
    # webcam index ("0"), device path, or logical stream name.
    source_identifier: Mapped[str | None] = mapped_column(String(255))
    zone_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("zones.id", ondelete="SET NULL"), index=True
    )
    direction: Mapped[CameraDirection] = mapped_column(
        str_enum(CameraDirection, "camera_direction"), default=CameraDirection.NONE, nullable=False
    )

    # RTSP configuration. Password is stored encrypted and never returned by user-facing APIs.
    rtsp_host: Mapped[str | None] = mapped_column(String(255))
    rtsp_port: Mapped[int | None] = mapped_column(Integer)
    rtsp_path: Mapped[str | None] = mapped_column(String(500))
    rtsp_username: Mapped[str | None] = mapped_column(String(120))
    rtsp_password_encrypted: Mapped[str | None] = mapped_column(Text)

    onvif_supported: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    onvif_metadata: Mapped[dict | None] = mapped_column(JSONType)
    # Processing configuration consumed by the AI engine (fps, resolution, detection params ...)
    processing_config: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    # Polygon regions in the camera image mapped to zones (normalised 0..1 coordinates):
    # [{"zone_id": "...", "polygon": [[x, y], ...]}]
    zone_regions: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    # Virtual entry/exit lines (normalised coordinates):
    # [{"line_id": "gate", "name": "...", "start": [x, y], "end": [x, y], "entry_side": "left"}]
    crossing_lines: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    config_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_test_device: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    connection_status: Mapped[CameraStatus] = mapped_column(
        str_enum(CameraStatus, "camera_status"), default=CameraStatus.UNKNOWN, nullable=False
    )
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_status_change_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_status_message: Mapped[str | None] = mapped_column(String(500))
    health_metrics: Mapped[dict | None] = mapped_column(JSONType)

    zone: Mapped[Zone | None] = relationship(back_populates="cameras", lazy="joined")
