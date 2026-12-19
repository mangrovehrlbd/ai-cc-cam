import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.models.enums import AlertSeverity, AlertStatus, AlertType
from app.schemas.common import ORMModel
from app.schemas.employee import EmployeeBrief
from app.schemas.event import CameraBrief


class AlertOut(ORMModel):
    id: uuid.UUID
    alert_type: AlertType
    severity: AlertSeverity
    status: AlertStatus
    title: str
    message: str
    triggered_at: datetime
    employee_id: uuid.UUID | None
    employee: EmployeeBrief | None
    camera_id: uuid.UUID | None
    camera: CameraBrief | None
    zone_id: uuid.UUID | None
    detection_event_id: uuid.UUID | None
    movement_session_id: uuid.UUID | None
    submission_id: uuid.UUID | None
    details: dict
    reviewed_by_id: uuid.UUID | None
    reviewed_at: datetime | None
    review_note: str | None


class AlertReview(BaseModel):
    status: AlertStatus = Field(description="ACKNOWLEDGED, RESOLVED or DISMISSED")
    note: str | None = Field(None, max_length=1000)

    @model_validator(mode="after")
    def _check(self) -> "AlertReview":
        if self.status == AlertStatus.OPEN:
            raise ValueError("cannot set status back to OPEN")
        return self


class SettingOut(BaseModel):
    key: str
    value: Any
    description: str | None
    updated_at: datetime | None


class SettingsUpdate(BaseModel):
    values: dict[str, Any] = Field(min_length=1)
