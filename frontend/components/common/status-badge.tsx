import { cn } from "@/lib/utils";
import { humanize } from "@/lib/format";

type Tone = "neutral" | "success" | "warning" | "danger" | "info" | "muted";

const TONE: Record<string, Tone> = {
  // presence / generic
  INSIDE: "success",
  OUTSIDE: "warning",
  UNKNOWN: "muted",
  ACTIVE: "success",
  INACTIVE: "muted",
  // cameras
  ONLINE: "success",
  DEGRADED: "warning",
  OFFLINE: "danger",
  // review
  PENDING_REVIEW: "warning",
  AUTO_ACCEPTED: "success",
  VERIFIED: "success",
  REJECTED: "danger",
  NOT_REQUIRED: "muted",
  // sessions
  OPEN: "info",
  CLOSED: "neutral",
  INCOMPLETE: "warning",
  OVERNIGHT: "muted",
  VOID: "muted",
  // face profiles
  PENDING: "warning",
  ENROLLED: "success",
  FAILED: "danger",
  REVOKED: "muted",
  // submissions
  APPROVED: "success",
  CANCELLED: "muted",
  MATCHED: "success",
  OUT_AS_PLANNED: "info",
  AWAITING_EXIT: "info",
  NOT_STARTED: "muted",
  LATE_RETURN: "warning",
  NO_EXIT_DETECTED: "warning",
  NOT_APPLICABLE: "muted",
  // alerts
  ACKNOWLEDGED: "info",
  RESOLVED: "success",
  DISMISSED: "muted",
  HIGH: "danger",
  MEDIUM: "warning",
  LOW: "neutral",
};

const STYLES: Record<Tone, string> = {
  neutral: "border-border bg-background text-foreground",
  success: "border-success/30 bg-success/10 text-success",
  warning: "border-warning/30 bg-warning/10 text-warning",
  danger: "border-brand/30 bg-brand/10 text-brand",
  info: "border-foreground/20 bg-foreground/5 text-foreground",
  muted: "border-border bg-muted text-muted-foreground",
};

/** Small, consistent status pill. The dot keeps it readable without relying on colour alone. */
export function StatusBadge({ value, label, className }: { value?: string | null; label?: string; className?: string }) {
  const tone = TONE[value ?? ""] ?? "neutral";
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-sm border px-1.5 py-0.5 text-xs font-medium whitespace-nowrap",
        STYLES[tone],
        className,
      )}
    >
      <span className="size-1.5 rounded-full bg-current" aria-hidden />
      {label ?? humanize(value)}
    </span>
  );
}

/** Confidence as a number with a thin bar; values under the threshold are marked. */
export function Confidence({ value, threshold = 0.8 }: { value?: number | null; threshold?: number }) {
  if (value === null || value === undefined) return <span className="text-muted-foreground">—</span>;
  const pct = Math.round(value * 100);
  return (
    <span className="inline-flex items-center gap-2 tabular" title={`${pct}% confidence`}>
      <span className="h-1 w-10 overflow-hidden rounded-full bg-muted">
        <span className={cn("block h-full", value >= threshold ? "bg-foreground" : "bg-warning")} style={{ width: `${pct}%` }} />
      </span>
      <span className="text-xs">{pct}%</span>
    </span>
  );
}
