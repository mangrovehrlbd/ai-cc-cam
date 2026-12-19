/** Formatting helpers and human labels for backend enums. */

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const dateOnly = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });
const timeOnly = new Intl.DateTimeFormat(undefined, { timeStyle: "short" });

export const fmtDateTime = (v?: string | null) => (v ? dateTime.format(new Date(v)) : "—");
export const fmtDate = (v?: string | null) => (v ? dateOnly.format(new Date(v.length === 10 ? `${v}T00:00:00` : v)) : "—");
export const fmtTime = (v?: string | null) => (v ? timeOnly.format(new Date(v)) : "—");

export function fmtRelative(v?: string | null): string {
  if (!v) return "Never";
  const diff = (Date.now() - new Date(v).getTime()) / 1000;
  if (diff < 60) return "Just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  return fmtDateTime(v);
}

export function fmtDuration(seconds?: number | null): string {
  if (seconds === null || seconds === undefined) return "—";
  const m = Math.round(seconds / 60);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

export const fmtPercent = (v?: number | null) => (v === null || v === undefined ? "—" : `${Math.round(v * 100)}%`);

/** "PENDING_REVIEW" -> "Pending review" */
/** Detection types that are experimental and must always be labelled as such. */
const EXPERIMENTAL = new Set(["POSSIBLE_PHONE_ACTIVITY"]);

export function humanize(v?: string | null): string {
  if (!v) return "—";
  if (EXPERIMENTAL.has(v)) return "Possible phone activity (experimental)";
  const s = v.replace(/_/g, " ").toLowerCase();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Local date (YYYY-MM-DD) for <input type="date"> and API date params. */
export function isoDate(d: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function addDays(d: Date, days: number): Date {
  const x = new Date(d);
  x.setDate(x.getDate() + days);
  return x;
}

/** Start of a local day as an ISO timestamp with offset (for `start`/`end` datetime filters). */
export function dayStartIso(date: string): string {
  return new Date(`${date}T00:00:00`).toISOString();
}

/** <input type="datetime-local"> value <-> ISO timestamp with timezone. */
export function toLocalInput(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return `${isoDate(d)}T${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}
export const fromLocalInput = (v: string) => new Date(v).toISOString();

export const SUBMISSION_CATEGORIES = [
  "CLIENT_MEETING",
  "SITE_VISIT",
  "OFFICIAL_WORK",
  "PERSONAL_BREAK",
  "PHONE_CALL",
  "OTHER",
] as const;

export const ZONE_TYPES = [
  "MAIN_GATE",
  "ENTRY_AREA",
  "EXIT_AREA",
  "MAIN_WORKSPACE",
  "CORRIDOR",
  "COMMON_AREA",
  "BREAK_AREA",
  "CUSTOM",
] as const;

export const EVENT_TYPES = [
  "ENTRY_DETECTED",
  "EXIT_DETECTED",
  "ZONE_ENTERED",
  "ZONE_EXITED",
  "FACE_RECOGNIZED",
  "UNKNOWN_PERSON",
  "PERSON_DETECTED",
  "MOVEMENT_DETECTED",
  "POSSIBLE_PHONE_ACTIVITY",
  "CAMERA_DISCONNECTED",
] as const;

export const REVIEW_STATUSES = ["PENDING_REVIEW", "AUTO_ACCEPTED", "VERIFIED", "REJECTED", "NOT_REQUIRED"] as const;

export const ALERT_TYPES = [
  "UNKNOWN_PERSON",
  "FREQUENT_EXIT",
  "PROLONGED_OUTSIDE",
  "UNEXPECTED_MOVEMENT",
  "PROLONGED_ZONE_ABSENCE",
  "POSSIBLE_LATE_BREAK_RETURN",
  "POSSIBLE_PHONE_ACTIVITY",
  "CAMERA_DISCONNECTED",
] as const;
