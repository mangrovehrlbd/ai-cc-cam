"""Permission catalogue and default role → permission mapping (RBAC)."""

from enum import StrEnum

from app.models.enums import RoleName


class Perm(StrEnum):
    USERS_MANAGE = "users:manage"
    ROLES_READ = "roles:read"

    DEPARTMENTS_READ = "departments:read"
    DEPARTMENTS_WRITE = "departments:write"
    EMPLOYEES_READ = "employees:read"
    EMPLOYEES_WRITE = "employees:write"
    BIOMETRICS_READ = "biometrics:read"
    BIOMETRICS_MANAGE = "biometrics:manage"

    CAMERAS_READ = "cameras:read"
    CAMERAS_WRITE = "cameras:write"
    ZONES_READ = "zones:read"
    ZONES_WRITE = "zones:write"

    EVENTS_READ = "events:read"
    EVENTS_REVIEW = "events:review"
    EVIDENCE_READ = "evidence:read"
    MOVEMENTS_READ = "movements:read"
    MOVEMENTS_CORRECT = "movements:correct"

    SUBMISSIONS_CREATE_OWN = "submissions:create_own"
    SUBMISSIONS_READ_OWN = "submissions:read_own"
    SUBMISSIONS_CREATE_ANY = "submissions:create_any"
    SUBMISSIONS_READ = "submissions:read"
    SUBMISSIONS_REVIEW = "submissions:review"

    ALERTS_READ = "alerts:read"
    ALERTS_REVIEW = "alerts:review"

    REPORTS_READ = "reports:read"
    DASHBOARD_READ = "dashboard:read"

    SETTINGS_READ = "settings:read"
    SETTINGS_MANAGE = "settings:manage"
    SERVICE_CLIENTS_MANAGE = "service_clients:manage"
    AUDIT_READ = "audit:read"


ALL_PERMISSIONS: list[str] = [p.value for p in Perm]

DEFAULT_ROLE_PERMISSIONS: dict[str, list[str]] = {
    RoleName.ADMIN: ALL_PERMISSIONS,
    RoleName.SUPERVISOR: [
        p.value
        for p in (
            Perm.ROLES_READ,
            Perm.DEPARTMENTS_READ,
            Perm.EMPLOYEES_READ,
            Perm.CAMERAS_READ,
            Perm.ZONES_READ,
            Perm.EVENTS_READ,
            Perm.EVENTS_REVIEW,
            Perm.EVIDENCE_READ,
            Perm.MOVEMENTS_READ,
            Perm.SUBMISSIONS_CREATE_OWN,
            Perm.SUBMISSIONS_READ_OWN,
            Perm.SUBMISSIONS_CREATE_ANY,
            Perm.SUBMISSIONS_READ,
            Perm.SUBMISSIONS_REVIEW,
            Perm.ALERTS_READ,
            Perm.ALERTS_REVIEW,
            Perm.REPORTS_READ,
            Perm.DASHBOARD_READ,
            Perm.SETTINGS_READ,
        )
    ],
    RoleName.EMPLOYEE: [
        Perm.SUBMISSIONS_CREATE_OWN.value,
        Perm.SUBMISSIONS_READ_OWN.value,
    ],
}

ROLE_DESCRIPTIONS: dict[str, str] = {
    RoleName.ADMIN: "Full administrative access, including biometrics, corrections and settings.",
    RoleName.SUPERVISOR: "Authorized supervisor: monitoring, review of events, alerts and submissions.",
    RoleName.EMPLOYEE: "Employee self-service: submit and view own outside-movement submissions.",
}
