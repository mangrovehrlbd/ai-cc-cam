import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum
from app.database.types import JSONType, UTCDateTime
from app.models.enums import ActorType, AlertSeverity, AlertStatus, AlertType
from app.utils.time import utcnow


class Alert(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An indicator requiring human review. Alerts never constitute a policy violation by themselves."""

    __tablename__ = "alerts"
    __table_args__ = (
        Index("ix_alerts_status_triggered", "status", "triggered_at"),
        Index("ix_alerts_employee_triggered", "employee_id", "triggered_at"),
    )

    alert_type: Mapped[AlertType] = mapped_column(str_enum(AlertType, "alert_type"), nullable=False)
    severity: Mapped[AlertSeverity] = mapped_column(
        str_enum(AlertSeverity, "alert_severity"), nullable=False
    )
    status: Mapped[AlertStatus] = mapped_column(
        str_enum(AlertStatus, "alert_status"), default=AlertStatus.OPEN, nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    triggered_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)

    employee_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("employees.id", ondelete="SET NULL")
    )
    camera_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("cameras.id", ondelete="SET NULL"), index=True
    )
    zone_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("zones.id", ondelete="SET NULL")
    )
    detection_event_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("detection_events.id", ondelete="SET NULL")
    )
    movement_session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("movement_sessions.id", ondelete="SET NULL")
    )
    submission_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("employee_movement_submissions.id", ondelete="SET NULL")
    )
    # Prevents duplicate alerts for the same underlying condition.
    dedupe_key: Mapped[str | None] = mapped_column(String(200), unique=True)
    details: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)

    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    review_note: Mapped[str | None] = mapped_column(Text)

    employee: Mapped["Employee | None"] = relationship(lazy="joined")  # noqa: F821
    camera: Mapped["Camera | None"] = relationship(lazy="joined")  # noqa: F821


class AuditLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_created", "created_at"),
        Index("ix_audit_logs_entity", "entity_type", "entity_id"),
    )

    actor_type: Mapped[ActorType] = mapped_column(str_enum(ActorType, "actor_type"), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    service_client_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("service_clients.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)


class SystemSetting(Base):
    """Runtime-configurable thresholds (alert rules, retention, matching tolerances)."""

    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict | list | int | float | str | bool] = mapped_column(JSONType, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, onupdate=utcnow, nullable=False
    )
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
