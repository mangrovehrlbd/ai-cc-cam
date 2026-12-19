"""Import all models so SQLAlchemy and Alembic see the full metadata."""

from app.database.base import Base
from app.models.alert import Alert, AuditLog, SystemSetting
from app.models.camera import Camera, Zone
from app.models.employee import Department, Employee, EmployeeFaceProfile
from app.models.event import (
    CorrectionRecord,
    DetectionEvent,
    EmployeeMovementSubmission,
    MovementSession,
)
from app.models.user import RevokedToken, Role, ServiceClient, User

__all__ = [
    "Alert",
    "AuditLog",
    "Base",
    "Camera",
    "CorrectionRecord",
    "Department",
    "DetectionEvent",
    "Employee",
    "EmployeeFaceProfile",
    "EmployeeMovementSubmission",
    "MovementSession",
    "RevokedToken",
    "Role",
    "ServiceClient",
    "SystemSetting",
    "User",
    "Zone",
]
