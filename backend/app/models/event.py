import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum
from app.database.types import JSONType, UTCDateTime
from app.models.enums import (
    EventType,
    RecordSource,
    ReviewStatus,
    SessionStatus,
    SessionType,
    SubmissionCategory,
    SubmissionMatchStatus,
    SubmissionStatus,
)
from app.utils.time import utcnow


class DetectionEvent(UUIDPrimaryKeyMixin, Base):
    """An event produced by the AI engine.

    The AI-reported fields are immutable after ingestion. Human review only changes
    the review fields (`review_status`, `employee_id`, `reviewed_*`) and every change
    is recorded in `correction_records`.
    """

    __tablename__ = "detection_events"
    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        Index("ix_detection_events_employee_time", "employee_id", "occurred_at"),
        Index("ix_detection_events_type_time", "event_type", "occurred_at"),
        Index("ix_detection_events_camera_time", "camera_id", "occurred_at"),
        Index("ix_detection_events_review", "review_status", "occurred_at"),
    )

    # Idempotency key supplied by the AI engine.
    external_event_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    camera_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("cameras.id", ondelete="RESTRICT"), nullable=False
    )
    event_type: Mapped[EventType] = mapped_column(str_enum(EventType, "event_type"), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    zone_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("zones.id", ondelete="SET NULL"), index=True
    )
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    # Identity confidence for face matches (may differ from detection confidence).
    identity_confidence: Mapped[float | None] = mapped_column(Float)
    # Tracking IDs are camera-local; they are NOT a cross-camera identity.
    tracking_id: Mapped[str | None] = mapped_column(String(100), index=True)
    evidence_ref: Mapped[str | None] = mapped_column(String(500))
    event_metadata: Mapped[dict] = mapped_column("metadata", JSONType, default=dict, nullable=False)

    # Immutable: the employee the AI engine suggested (may be uncertain).
    reported_employee_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("employees.id", ondelete="SET NULL")
    )

    # Effective attribution: set only for confident matches or after human verification.
    employee_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("employees.id", ondelete="SET NULL")
    )
    review_status: Mapped[ReviewStatus] = mapped_column(
        str_enum(ReviewStatus, "review_status"), nullable=False
    )
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    review_note: Mapped[str | None] = mapped_column(Text)
    # True once movement/presence processing has consumed this event.
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    camera: Mapped["Camera"] = relationship(lazy="joined")  # noqa: F821
    zone: Mapped["Zone | None"] = relationship(lazy="joined")  # noqa: F821
    employee: Mapped["Employee | None"] = relationship(  # noqa: F821
        foreign_keys=[employee_id], lazy="joined"
    )
    reported_employee: Mapped["Employee | None"] = relationship(  # noqa: F821
        foreign_keys=[reported_employee_id]
    )


class MovementSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A derived interval: time outside the premises, or time spent in an indoor zone."""

    __tablename__ = "movement_sessions"
    __table_args__ = (
        CheckConstraint(
            "ended_at IS NULL OR started_at IS NULL OR ended_at >= started_at",
            name="end_after_start",
        ),
        CheckConstraint(
            "(session_type = 'ZONE' AND zone_id IS NOT NULL) OR session_type <> 'ZONE'",
            name="zone_session_has_zone",
        ),
        Index("ix_movement_sessions_employee_start", "employee_id", "started_at"),
        Index("ix_movement_sessions_open", "employee_id", "session_type", "status"),
    )

    employee_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False
    )
    session_type: Mapped[SessionType] = mapped_column(
        str_enum(SessionType, "session_type"), nullable=False
    )
    zone_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("zones.id", ondelete="SET NULL"), index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[SessionStatus] = mapped_column(
        str_enum(SessionStatus, "session_status"), nullable=False
    )
    source: Mapped[RecordSource] = mapped_column(
        str_enum(RecordSource, "record_source"), default=RecordSource.AI, nullable=False
    )
    start_event_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("detection_events.id", ondelete="SET NULL")
    )
    end_event_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("detection_events.id", ondelete="SET NULL")
    )
    # Quality flags, e.g. ["MISSING_ENTRY", "MISSING_EXIT", "IMPLICIT_CLOSE"]
    flags: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    is_corrected: Mapped[bool] = mapped_column(default=False, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)

    employee: Mapped["Employee"] = relationship(lazy="joined")  # noqa: F821
    zone: Mapped["Zone | None"] = relationship(lazy="joined")  # noqa: F821


class CorrectionRecord(UUIDPrimaryKeyMixin, Base):
    """Append-only history of human corrections to AI-derived data."""

    __tablename__ = "correction_records"
    __table_args__ = (Index("ix_correction_records_entity", "entity_type", "entity_id"),)

    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    before: Mapped[dict | None] = mapped_column(JSONType)
    after: Mapped[dict | None] = mapped_column(JSONType)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    corrected_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)


class EmployeeMovementSubmission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "employee_movement_submissions"
    __table_args__ = (
        CheckConstraint(
            "expected_return_at > departure_at", name="return_after_departure"
        ),
        Index("ix_submissions_employee_departure", "employee_id", "departure_at"),
    )

    employee_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False
    )
    submitted_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    category: Mapped[SubmissionCategory] = mapped_column(
        str_enum(SubmissionCategory, "submission_category"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    destination: Mapped[str | None] = mapped_column(String(255))
    departure_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    expected_return_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[SubmissionStatus] = mapped_column(
        str_enum(SubmissionStatus, "submission_status"),
        default=SubmissionStatus.PENDING,
        nullable=False,
    )
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    review_note: Mapped[str | None] = mapped_column(Text)

    # CCTV comparison result
    match_status: Mapped[SubmissionMatchStatus] = mapped_column(
        str_enum(SubmissionMatchStatus, "submission_match_status"),
        default=SubmissionMatchStatus.NOT_STARTED,
        nullable=False,
    )
    matched_session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("movement_sessions.id", ondelete="SET NULL")
    )
    actual_departure_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    actual_return_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    comparison_details: Mapped[dict | None] = mapped_column(JSONType)
    compared_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    employee: Mapped["Employee"] = relationship(lazy="joined")  # noqa: F821
