import uuid
from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.models.enums import SubmissionCategory, SubmissionMatchStatus, SubmissionStatus
from app.schemas.common import AwareDatetime, ORMModel
from app.schemas.employee import EmployeeBrief


class SubmissionCreate(BaseModel):
    employee_id: uuid.UUID | None = Field(
        None, description="Required when submitting on behalf of another employee"
    )
    category: SubmissionCategory
    reason: str = Field(min_length=1, max_length=1000)
    destination: str | None = Field(None, max_length=255)
    departure_at: AwareDatetime
    expected_return_at: AwareDatetime
    note: str | None = Field(None, max_length=2000)

    @model_validator(mode="after")
    def _check(self) -> "SubmissionCreate":
        if self.expected_return_at <= self.departure_at:
            raise ValueError("expected_return_at must be after departure_at")
        if (self.expected_return_at - self.departure_at).total_seconds() > 24 * 3600:
            raise ValueError("a single submission cannot exceed 24 hours")
        return self


class SubmissionUpdate(BaseModel):
    reason: str | None = Field(None, min_length=1, max_length=1000)
    destination: str | None = Field(None, max_length=255)
    departure_at: AwareDatetime | None = None
    expected_return_at: AwareDatetime | None = None
    note: str | None = Field(None, max_length=2000)


class SubmissionReview(BaseModel):
    decision: SubmissionStatus = Field(description="APPROVED or REJECTED")
    note: str | None = Field(None, max_length=1000)

    @model_validator(mode="after")
    def _check(self) -> "SubmissionReview":
        if self.decision not in (SubmissionStatus.APPROVED, SubmissionStatus.REJECTED):
            raise ValueError("decision must be APPROVED or REJECTED")
        return self


class SubmissionOut(ORMModel):
    id: uuid.UUID
    employee_id: uuid.UUID
    employee: EmployeeBrief
    submitted_by_id: uuid.UUID | None
    category: SubmissionCategory
    reason: str
    destination: str | None
    departure_at: datetime
    expected_return_at: datetime
    note: str | None
    status: SubmissionStatus
    reviewed_by_id: uuid.UUID | None
    reviewed_at: datetime | None
    review_note: str | None
    match_status: SubmissionMatchStatus
    matched_session_id: uuid.UUID | None
    actual_departure_at: datetime | None
    actual_return_at: datetime | None
    comparison_details: dict | None
    compared_at: datetime | None
    created_at: datetime
