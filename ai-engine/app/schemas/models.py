"""Engine data contracts: camera configuration (from the backend) and outgoing events.

`EngineEvent.to_backend()` produces exactly the payload accepted by the backend's
`POST /api/v1/internal/events` endpoint.
"""

import math
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class EventType(StrEnum):
    PERSON_DETECTED = "PERSON_DETECTED"
    FACE_RECOGNIZED = "FACE_RECOGNIZED"
    UNKNOWN_PERSON = "UNKNOWN_PERSON"
    ENTRY_DETECTED = "ENTRY_DETECTED"
    EXIT_DETECTED = "EXIT_DETECTED"
    ZONE_ENTERED = "ZONE_ENTERED"
    ZONE_EXITED = "ZONE_EXITED"
    MOVEMENT_DETECTED = "MOVEMENT_DETECTED"
    POSSIBLE_PHONE_ACTIVITY = "POSSIBLE_PHONE_ACTIVITY"
    CAMERA_DISCONNECTED = "CAMERA_DISCONNECTED"


class ZoneRegion(BaseModel):
    zone_id: uuid.UUID
    polygon: list[tuple[float, float]] = Field(min_length=3)
    zone_name: str | None = None
    zone_type: str | None = None
    is_restricted: bool = False


class CrossingLine(BaseModel):
    line_id: str
    name: str | None = None
    start: tuple[float, float]
    end: tuple[float, float]
    entry_side: Literal["left", "right"]
    zone_id: uuid.UUID | None = None


class CameraConfig(BaseModel):
    """Mirrors the backend's CameraInternalConfig."""

    id: uuid.UUID
    name: str
    camera_type: str
    source_identifier: str | None = None
    stream_url: str | None = None
    zone_id: uuid.UUID | None = None
    zone_type: str | None = None
    direction: str = "NONE"
    onvif_supported: bool = False
    processing_config: dict[str, Any] = Field(default_factory=dict)
    zone_regions: list[ZoneRegion] = Field(default_factory=list)
    crossing_lines: list[CrossingLine] = Field(default_factory=list)
    config_version: int = 1
    is_test_device: bool = False

    def __repr__(self) -> str:  # never print stream credentials
        return f"CameraConfig(id={self.id}, name={self.name!r}, type={self.camera_type}, v={self.config_version})"

    __str__ = __repr__

    @property
    def source_key(self) -> str:
        """Identity of the physical stream (used to avoid opening it twice)."""
        if self.camera_type == "IP_CAMERA" and self.stream_url:
            return self.stream_url
        return f"local:{self.source_identifier}"


class EngineEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: f"evt-{uuid.uuid4().hex}")
    camera_id: uuid.UUID
    event_type: EventType
    timestamp: datetime
    employee_id: uuid.UUID | None = None
    tracking_id: str | None = None
    zone_id: uuid.UUID | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    identity_confidence: float | None = Field(None, ge=0.0, le=1.0)
    review_status: Literal["AUTO", "PENDING_REVIEW"] | None = None
    evidence_reference: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("timestamp")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        return v.astimezone(UTC)

    def to_backend(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "event_id": self.event_id,
            "camera_id": str(self.camera_id),
            "event_type": self.event_type.value,
            "timestamp": self.timestamp.isoformat(),
            "confidence": round(float(self.confidence), 4),
            "metadata": _jsonable(self.metadata),
        }
        optional = {
            "employee_id": str(self.employee_id) if self.employee_id else None,
            "tracking_id": self.tracking_id,
            "zone_id": str(self.zone_id) if self.zone_id else None,
            "identity_confidence": (round(float(self.identity_confidence), 4)
                                    if self.identity_confidence is not None else None),
            "review_status": self.review_status,
            "evidence_reference": self.evidence_reference,
        }
        body.update({k: v for k, v in optional.items() if v is not None})
        return body


def _jsonable(value: Any) -> Any:
    """Convert numpy scalars/arrays, tuples, UUIDs and datetimes in metadata to plain JSON types."""
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if hasattr(value, "tolist"):  # numpy scalar or array
        return _jsonable(value.tolist())
    if isinstance(value, (uuid.UUID, datetime)):
        return str(value) if isinstance(value, uuid.UUID) else value.isoformat()
    return str(value)


def utc_from_ts(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=UTC)
