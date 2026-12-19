import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, Float, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum
from app.database.types import UTCDateTime
from app.models.enums import EmployeeStatus, FaceProfileStatus, PresenceStatus


class Department(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "departments"

    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    employees: Mapped[list["Employee"]] = relationship(back_populates="department")


class Employee(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "employees"
    __table_args__ = (
        Index("ix_employees_status_presence", "status", "presence_status"),
    )

    employee_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), index=True, nullable=False)
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("departments.id", ondelete="SET NULL"), index=True
    )
    designation: Mapped[str | None] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(255), unique=True)
    phone: Mapped[str | None] = mapped_column(String(40))
    address: Mapped[str | None] = mapped_column(Text)
    joined_on: Mapped[date | None] = mapped_column(Date)
    profile_photo_path: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[EmployeeStatus] = mapped_column(
        str_enum(EmployeeStatus, "employee_status"), default=EmployeeStatus.ACTIVE, nullable=False
    )
    # Zone where the employee is normally expected to work (for absence indicators).
    designated_zone_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("zones.id", ondelete="SET NULL")
    )

    # --- Derived presence state (maintained from reliable entry/exit events) ---
    presence_status: Mapped[PresenceStatus] = mapped_column(
        str_enum(PresenceStatus, "presence_status"), default=PresenceStatus.UNKNOWN, nullable=False
    )
    presence_updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    current_zone_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("zones.id", ondelete="SET NULL")
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_seen_camera_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("cameras.id", ondelete="SET NULL")
    )

    department: Mapped[Department | None] = relationship(back_populates="employees", lazy="joined")
    designated_zone: Mapped["Zone | None"] = relationship(foreign_keys=[designated_zone_id])  # noqa: F821
    current_zone: Mapped["Zone | None"] = relationship(foreign_keys=[current_zone_id])  # noqa: F821
    face_profiles: Mapped[list["EmployeeFaceProfile"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )


class EmployeeFaceProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Face-enrolment metadata.

    No raw face images or embeddings are stored here. `reference_encrypted` is an
    encrypted pointer to the template held by the AI engine's secure store.
    """

    __tablename__ = "employee_face_profiles"

    employee_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("employees.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[FaceProfileStatus] = mapped_column(
        str_enum(FaceProfileStatus, "face_profile_status"),
        default=FaceProfileStatus.PENDING,
        nullable=False,
    )
    consent_obtained: Mapped[bool] = mapped_column(Boolean, nullable=False)
    consent_recorded_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    consent_recorded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    consent_document_ref: Mapped[str | None] = mapped_column(String(500))
    reference_encrypted: Mapped[str | None] = mapped_column(Text)
    model_name: Mapped[str | None] = mapped_column(String(100))
    model_version: Mapped[str | None] = mapped_column(String(50))
    quality_score: Mapped[float | None] = mapped_column(Float)
    sample_count: Mapped[int | None] = mapped_column(Integer)
    enrolled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_reason: Mapped[str | None] = mapped_column(Text)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)

    employee: Mapped[Employee] = relationship(back_populates="face_profiles")
