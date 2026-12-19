/** Permission names issued by the backend (app/core/permissions.py). */
export const P = {
  USERS_MANAGE: "users:manage",
  ROLES_READ: "roles:read",
  DEPARTMENTS_READ: "departments:read",
  DEPARTMENTS_WRITE: "departments:write",
  EMPLOYEES_READ: "employees:read",
  EMPLOYEES_WRITE: "employees:write",
  BIOMETRICS_READ: "biometrics:read",
  BIOMETRICS_MANAGE: "biometrics:manage",
  CAMERAS_READ: "cameras:read",
  CAMERAS_WRITE: "cameras:write",
  ZONES_READ: "zones:read",
  ZONES_WRITE: "zones:write",
  EVENTS_READ: "events:read",
  EVENTS_REVIEW: "events:review",
  EVIDENCE_READ: "evidence:read",
  MOVEMENTS_READ: "movements:read",
  MOVEMENTS_CORRECT: "movements:correct",
  SUBMISSIONS_CREATE_OWN: "submissions:create_own",
  SUBMISSIONS_READ_OWN: "submissions:read_own",
  SUBMISSIONS_READ: "submissions:read",
  SUBMISSIONS_REVIEW: "submissions:review",
  ALERTS_READ: "alerts:read",
  ALERTS_REVIEW: "alerts:review",
  REPORTS_READ: "reports:read",
  DASHBOARD_READ: "dashboard:read",
  SETTINGS_READ: "settings:read",
  SETTINGS_MANAGE: "settings:manage",
  SERVICE_CLIENTS_MANAGE: "service_clients:manage",
  AUDIT_READ: "audit:read",
} as const;

export type Permission = (typeof P)[keyof typeof P];

/** Users with this permission use the management console; everyone else uses the employee portal. */
export const CONSOLE_PERMISSION: Permission = P.DASHBOARD_READ;
