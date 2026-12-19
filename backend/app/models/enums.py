"""Domain enumerations shared by models and schemas."""

from enum import StrEnum


class RoleName(StrEnum):
    ADMIN = "ADMIN"
    SUPERVISOR = "SUPERVISOR"
    EMPLOYEE = "EMPLOYEE"


class EmployeeStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class PresenceStatus(StrEnum):
    INSIDE = "INSIDE"
    OUTSIDE = "OUTSIDE"
    UNKNOWN = "UNKNOWN"


class FaceProfileStatus(StrEnum):
    PENDING = "PENDING"  # consent recorded, waiting for AI service to enrol
    ENROLLED = "ENROLLED"  # AI service confirmed enrolment reference
    FAILED = "FAILED"
    REVOKED = "REVOKED"  # consent withdrawn / profile disabled


class ZoneType(StrEnum):
    MAIN_GATE = "MAIN_GATE"
    ENTRY_AREA = "ENTRY_AREA"
    EXIT_AREA = "EXIT_AREA"
    MAIN_WORKSPACE = "MAIN_WORKSPACE"
    CORRIDOR = "CORRIDOR"
    COMMON_AREA = "COMMON_AREA"
    BREAK_AREA = "BREAK_AREA"
    CUSTOM = "CUSTOM"


class CameraType(StrEnum):
    IP_CAMERA = "IP_CAMERA"
    WEBCAM = "WEBCAM"  # local test device driven by the AI engine
    OTHER = "OTHER"


class CameraDirection(StrEnum):
    """Role of a camera at a premises boundary."""

    ENTRY = "ENTRY"
    EXIT = "EXIT"
    BIDIRECTIONAL = "BIDIRECTIONAL"
    NONE = "NONE"


class CameraStatus(StrEnum):
    UNKNOWN = "UNKNOWN"
    ONLINE = "ONLINE"
    DEGRADED = "DEGRADED"
    OFFLINE = "OFFLINE"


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


class ReviewStatus(StrEnum):
    NOT_REQUIRED = "NOT_REQUIRED"  # no identity involved (e.g. camera events)
    AUTO_ACCEPTED = "AUTO_ACCEPTED"  # identity confidence above threshold
    PENDING_REVIEW = "PENDING_REVIEW"  # uncertain: identity NOT assigned
    VERIFIED = "VERIFIED"  # confirmed by a human reviewer
    REJECTED = "REJECTED"  # reviewer rejected the detection


class SessionType(StrEnum):
    OUTSIDE = "OUTSIDE"  # employee left premises (EXIT -> ENTRY)
    ZONE = "ZONE"  # employee present in an indoor zone


class SessionStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    INCOMPLETE = "INCOMPLETE"  # missing start or end event
    OVERNIGHT = "OVERNIGHT"  # spans local day boundary: end of day departure, excluded from outside totals
    VOID = "VOID"  # voided by an administrator


class RecordSource(StrEnum):
    AI = "AI"
    MANUAL = "MANUAL"


class SubmissionCategory(StrEnum):
    CLIENT_MEETING = "CLIENT_MEETING"
    SITE_VISIT = "SITE_VISIT"
    OFFICIAL_WORK = "OFFICIAL_WORK"
    PERSONAL_BREAK = "PERSONAL_BREAK"
    PHONE_CALL = "PHONE_CALL"
    OTHER = "OTHER"


class SubmissionStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class SubmissionMatchStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"  # departure time not reached yet
    AWAITING_EXIT = "AWAITING_EXIT"  # within tolerance, no exit seen yet
    OUT_AS_PLANNED = "OUT_AS_PLANNED"  # exit seen, return not yet due
    MATCHED = "MATCHED"  # exit and return consistent with submission
    LATE_RETURN = "LATE_RETURN"  # returned (or still out) after expected return + tolerance
    NO_EXIT_DETECTED = "NO_EXIT_DETECTED"  # no matching exit detected
    NOT_APPLICABLE = "NOT_APPLICABLE"  # rejected / cancelled


class AlertType(StrEnum):
    UNKNOWN_PERSON = "UNKNOWN_PERSON"
    FREQUENT_EXIT = "FREQUENT_EXIT"
    PROLONGED_OUTSIDE = "PROLONGED_OUTSIDE"
    UNEXPECTED_MOVEMENT = "UNEXPECTED_MOVEMENT"
    PROLONGED_ZONE_ABSENCE = "PROLONGED_ZONE_ABSENCE"
    CAMERA_DISCONNECTED = "CAMERA_DISCONNECTED"
    POSSIBLE_LATE_BREAK_RETURN = "POSSIBLE_LATE_BREAK_RETURN"
    POSSIBLE_PHONE_ACTIVITY = "POSSIBLE_PHONE_ACTIVITY"


class AlertSeverity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class AlertStatus(StrEnum):
    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"
    DISMISSED = "DISMISSED"  # false positive / not a concern


class ActorType(StrEnum):
    USER = "USER"
    SERVICE = "SERVICE"
    SYSTEM = "SYSTEM"
