import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models.enums import FaceProfileStatus
from app.schemas.common import ORMModel


class ServiceClientCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ServiceClientOut(ORMModel):
    id: uuid.UUID
    name: str
    key_prefix: str
    is_active: bool
    last_seen_at: datetime | None
    last_status_at: datetime | None
    created_at: datetime


class ServiceClientCreated(ServiceClientOut):
    api_key: str = Field(description="Shown only once. Store it securely in the AI engine.")


class ProcessingStatusReport(BaseModel):
    """Processing status pushed by the AI engine."""

    engine_version: str | None = Field(None, max_length=50)
    state: str = Field(max_length=30, description="e.g. RUNNING, DEGRADED, STOPPED")
    active_cameras: list[uuid.UUID] = Field(default_factory=list)
    queue_depth: int | None = Field(None, ge=0)
    avg_inference_ms: float | None = Field(None, ge=0)
    models: dict[str, str] = Field(default_factory=dict)
    message: str | None = Field(None, max_length=500)
    extra: dict[str, Any] = Field(default_factory=dict)


class ProcessingStatusOut(BaseModel):
    service_client_id: uuid.UUID
    name: str
    is_active: bool
    last_seen_at: datetime | None
    last_status_at: datetime | None
    is_stale: bool
    status: dict | None


class EnrollmentReference(BaseModel):
    """Authorized enrolment work item for the AI engine."""

    profile_id: uuid.UUID
    employee_id: uuid.UUID
    employee_code: str
    status: FaceProfileStatus
    reference: str | None = Field(description="Decrypted template pointer (internal only)")
    model_name: str | None
    model_version: str | None


class EnrollmentResult(BaseModel):
    success: bool
    reference: str | None = Field(
        None, max_length=1000, description="Pointer to the template in the AI engine's secure store"
    )
    model_name: str | None = Field(None, max_length=100)
    model_version: str | None = Field(None, max_length=50)
    quality_score: float | None = Field(None, ge=0, le=1)
    sample_count: int | None = Field(None, ge=0)
    failure_reason: str | None = Field(None, max_length=1000)
