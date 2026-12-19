"""Entity repositories."""

import uuid
from datetime import datetime

from sqlalchemy import Select, and_, func, or_, select

from app.models import (
    Alert,
    Camera,
    Department,
    DetectionEvent,
    Employee,
    EmployeeFaceProfile,
    EmployeeMovementSubmission,
    MovementSession,
    Role,
    ServiceClient,
    User,
    Zone,
)
from app.models.enums import (
    AlertStatus,
    EmployeeStatus,
    EventType,
    SessionStatus,
    SessionType,
)
from app.repositories.base import BaseRepository, escape_like


class RoleRepository(BaseRepository[Role]):
    model = Role
    label = "Role"

    def by_name(self, name: str) -> Role | None:
        return self.db.scalar(select(Role).where(Role.name == name))


class UserRepository(BaseRepository[User]):
    model = User
    label = "User"

    def by_email(self, email: str) -> User | None:
        return self.db.scalar(select(User).where(func.lower(User.email) == email.lower()))

    def by_employee(self, employee_id: uuid.UUID) -> User | None:
        return self.db.scalar(select(User).where(User.employee_id == employee_id))

    def search(self, q: str | None, role: str | None, is_active: bool | None) -> Select:
        stmt = select(User).join(Role)
        if q:
            like = f"%{escape_like(q.lower())}%"
            stmt = stmt.where(
                or_(func.lower(User.email).like(like, escape="\\"),
                    func.lower(User.full_name).like(like, escape="\\"))
            )
        if role:
            stmt = stmt.where(Role.name == role)
        if is_active is not None:
            stmt = stmt.where(User.is_active == is_active)
        return stmt.order_by(User.created_at.desc())


class DepartmentRepository(BaseRepository[Department]):
    model = Department
    label = "Department"


class EmployeeRepository(BaseRepository[Employee]):
    model = Employee
    label = "Employee"

    def by_code(self, code: str) -> Employee | None:
        return self.db.scalar(select(Employee).where(Employee.employee_code == code))

    def search(
        self,
        q: str | None = None,
        department_id: uuid.UUID | None = None,
        status: EmployeeStatus | None = None,
        presence_status=None,
        designation: str | None = None,
    ) -> Select:
        stmt = select(Employee)
        if q:
            like = f"%{escape_like(q.lower())}%"
            stmt = stmt.where(
                or_(
                    func.lower(Employee.full_name).like(like, escape="\\"),
                    func.lower(Employee.employee_code).like(like, escape="\\"),
                    func.lower(Employee.email).like(like, escape="\\"),
                )
            )
        if department_id:
            stmt = stmt.where(Employee.department_id == department_id)
        if status:
            stmt = stmt.where(Employee.status == status)
        if presence_status:
            stmt = stmt.where(Employee.presence_status == presence_status)
        if designation:
            stmt = stmt.where(
                func.lower(Employee.designation).like(f"%{escape_like(designation.lower())}%", escape="\\")
            )
        return stmt.order_by(Employee.full_name)

    def active_ids(self) -> list[uuid.UUID]:
        return list(self.db.scalars(select(Employee.id).where(Employee.status == EmployeeStatus.ACTIVE)))


class FaceProfileRepository(BaseRepository[EmployeeFaceProfile]):
    model = EmployeeFaceProfile
    label = "Face profile"


class ZoneRepository(BaseRepository[Zone]):
    model = Zone
    label = "Zone"


class CameraRepository(BaseRepository[Camera]):
    model = Camera
    label = "Camera"


class EventRepository(BaseRepository[DetectionEvent]):
    model = DetectionEvent
    label = "Detection event"

    def by_external_id(self, external_id: str) -> DetectionEvent | None:
        return self.db.scalar(
            select(DetectionEvent).where(DetectionEvent.external_event_id == external_id)
        )

    def filter(
        self,
        *,
        event_types: list[EventType] | None = None,
        camera_id: uuid.UUID | None = None,
        employee_id: uuid.UUID | None = None,
        zone_id: uuid.UUID | None = None,
        review_status=None,
        start: datetime | None = None,
        end: datetime | None = None,
        min_confidence: float | None = None,
        tracking_id: str | None = None,
    ) -> Select:
        stmt = select(DetectionEvent)
        if event_types:
            stmt = stmt.where(DetectionEvent.event_type.in_(event_types))
        if camera_id:
            stmt = stmt.where(DetectionEvent.camera_id == camera_id)
        if employee_id:
            stmt = stmt.where(DetectionEvent.employee_id == employee_id)
        if zone_id:
            stmt = stmt.where(DetectionEvent.zone_id == zone_id)
        if review_status:
            stmt = stmt.where(DetectionEvent.review_status == review_status)
        if start:
            stmt = stmt.where(DetectionEvent.occurred_at >= start)
        if end:
            stmt = stmt.where(DetectionEvent.occurred_at < end)
        if min_confidence is not None:
            stmt = stmt.where(DetectionEvent.confidence >= min_confidence)
        if tracking_id:
            stmt = stmt.where(DetectionEvent.tracking_id == tracking_id)
        return stmt.order_by(DetectionEvent.occurred_at.desc())


class SessionRepository(BaseRepository[MovementSession]):
    model = MovementSession
    label = "Movement session"

    def open_session(
        self, employee_id: uuid.UUID, session_type: SessionType, zone_id: uuid.UUID | None = None
    ) -> MovementSession | None:
        stmt = select(MovementSession).where(
            MovementSession.employee_id == employee_id,
            MovementSession.session_type == session_type,
            MovementSession.status == SessionStatus.OPEN,
        )
        if zone_id is not None:
            stmt = stmt.where(MovementSession.zone_id == zone_id)
        return self.db.scalars(stmt.order_by(MovementSession.started_at.desc())).first()

    def open_sessions(self, employee_id: uuid.UUID, session_type: SessionType) -> list[MovementSession]:
        return list(
            self.db.scalars(
                select(MovementSession).where(
                    MovementSession.employee_id == employee_id,
                    MovementSession.session_type == session_type,
                    MovementSession.status == SessionStatus.OPEN,
                )
            ).unique()
        )

    def overlapping(
        self,
        start: datetime,
        end: datetime,
        *,
        session_type: SessionType | None = None,
        employee_id: uuid.UUID | None = None,
        zone_id: uuid.UUID | None = None,
        include_statuses: tuple[SessionStatus, ...] = (
            SessionStatus.OPEN,
            SessionStatus.CLOSED,
            SessionStatus.INCOMPLETE,
        ),
    ) -> list[MovementSession]:
        stmt = select(MovementSession).where(
            MovementSession.status.in_(include_statuses),
            or_(MovementSession.started_at.is_(None), MovementSession.started_at < end),
            or_(MovementSession.ended_at.is_(None), MovementSession.ended_at >= start),
            # incomplete sessions with neither bound are meaningless for windows
            or_(MovementSession.started_at.is_not(None), MovementSession.ended_at.is_not(None)),
        )
        if session_type:
            stmt = stmt.where(MovementSession.session_type == session_type)
        if employee_id:
            stmt = stmt.where(MovementSession.employee_id == employee_id)
        if zone_id:
            stmt = stmt.where(MovementSession.zone_id == zone_id)
        return list(self.db.scalars(stmt.order_by(MovementSession.started_at)).unique())


class SubmissionRepository(BaseRepository[EmployeeMovementSubmission]):
    model = EmployeeMovementSubmission
    label = "Movement submission"


class AlertRepository(BaseRepository[Alert]):
    model = Alert
    label = "Alert"

    def by_dedupe_key(self, key: str) -> Alert | None:
        return self.db.scalar(select(Alert).where(Alert.dedupe_key == key))

    def active_count(self) -> int:
        return self.db.scalar(
            select(func.count()).select_from(Alert).where(
                Alert.status.in_([AlertStatus.OPEN, AlertStatus.ACKNOWLEDGED])
            )
        ) or 0


class ServiceClientRepository(BaseRepository[ServiceClient]):
    model = ServiceClient
    label = "Service client"

    def by_key_hash(self, key_hash: str) -> ServiceClient | None:
        return self.db.scalar(
            select(ServiceClient).where(
                and_(ServiceClient.key_hash == key_hash, ServiceClient.is_active.is_(True))
            )
        )
