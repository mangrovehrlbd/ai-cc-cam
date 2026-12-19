/**
 * Friendly aliases over the types generated from the backend OpenAPI spec (schema.d.ts).
 * Regenerate with `npm run gen:api` whenever the backend contract changes.
 */
import type { components } from "./schema";

type S = components["schemas"];

export type Page<T> = { items: T[]; total: number; page: number; page_size: number; pages: number };

export type TokenResponse = S["TokenResponse"];
export type CurrentUser = S["CurrentUserOut"];

export type Department = S["DepartmentOut"];
export type DepartmentCreate = S["DepartmentCreate"];
export type Employee = S["EmployeeOut"];
export type EmployeeCreate = S["EmployeeCreate"];
export type EmployeeUpdate = S["EmployeeUpdate"];
export type EmployeeBrief = S["EmployeeBrief"];
export type FaceProfile = S["FaceProfileOut"];

export type Zone = S["ZoneOut"];
export type ZoneCreate = S["ZoneCreate"];
export type ZoneUpdate = S["ZoneUpdate"];
export type Camera = S["CameraOut"];
export type CameraCreate = S["CameraCreate"];
export type CameraUpdate = S["CameraUpdate"];

export type DetectionEvent = S["DetectionEventOut"];
export type EventReview = S["EventReviewRequest"];
export type MovementSession = S["MovementSessionOut"];
export type OwnMovement = S["OwnMovementOut"];
export type Presence = S["PresenceOut"];
export type TimelineItem = S["TimelineItem"];

export type Submission = S["SubmissionOut"];
export type SubmissionCreate = S["SubmissionCreate"];
export type SubmissionUpdate = S["SubmissionUpdate"];
export type SubmissionReview = S["SubmissionReview"];

export type Alert = S["AlertOut"];
export type AlertReview = S["AlertReview"];

export type Setting = S["SettingOut"];
export type User = S["UserOut"];
export type UserCreate = S["UserCreate"];
export type UserUpdate = S["UserUpdate"];
export type Role = S["RoleOut"];
export type ServiceClient = S["ServiceClientOut"];
export type ServiceClientCreated = S["ServiceClientCreated"];
export type ProcessingStatus = S["ProcessingStatusOut"];

export type EmployeeStatus = S["EmployeeStatus"];
export type PresenceStatus = S["PresenceStatus"];
export type CameraType = S["CameraType"];
export type CameraStatus = S["CameraStatus"];
export type CameraDirection = S["CameraDirection"];
export type ZoneType = S["ZoneType"];
export type EventType = S["EventType"];
export type ReviewStatus = S["ReviewStatus"];
export type SessionStatus = S["SessionStatus"];
export type SubmissionCategory = S["SubmissionCategory"];
export type SubmissionStatus = S["SubmissionStatus"];
export type SubmissionMatchStatus = S["SubmissionMatchStatus"];
export type AlertType = S["AlertType"];
export type AlertSeverity = S["AlertSeverity"];
export type AlertStatus = S["AlertStatus"];

/** GET /dashboard/summary (untyped in OpenAPI; mirrors dashboard_service.summary). */
export type DashboardSummary = {
  date: string;
  generated_at: string;
  employees: {
    total_registered: number;
    active: number;
    currently_inside: number;
    currently_outside: number;
    unknown_or_not_arrived: number;
  };
  today: { entries: number; exits: number; pending_review_events: number; unknown_person_detections: number };
  alerts: { active_total: number; by_severity: Record<string, number> };
  cameras: { total: number; enabled: number; by_status: Record<string, number> };
};

/** JSON output of every /reports/* endpoint (ReportData.as_json). */
export type ReportJson = {
  key: string;
  title: string;
  period: string;
  generated_at: string | null;
  columns: { key: string; label: string }[];
  rows: Record<string, unknown>[];
  summary: Record<string, unknown>;
  notes: string[];
};

/** Error body returned by the backend for every failed request. */
export type ApiErrorBody = {
  error: { code: string; message: string; details?: unknown; request_id?: string };
};
