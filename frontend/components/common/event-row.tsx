import Link from "next/link";
import { ArrowDownLeft, ArrowUpRight, CameraOff, LogIn, LogOut, ScanFace, User, UserX } from "lucide-react";
import type { DetectionEvent } from "@/lib/api/types";
import { fmtRelative, humanize } from "@/lib/format";
import { StatusBadge } from "./status-badge";

const ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  ENTRY_DETECTED: LogIn,
  EXIT_DETECTED: LogOut,
  ZONE_ENTERED: ArrowDownLeft,
  ZONE_EXITED: ArrowUpRight,
  FACE_RECOGNIZED: ScanFace,
  UNKNOWN_PERSON: UserX,
  CAMERA_DISCONNECTED: CameraOff,
};

export const isTestEvent = (e: DetectionEvent) => Boolean((e.metadata as Record<string, unknown>)?.test_event);

/** One line per detection event, used in feeds (dashboard, live monitoring). */
export function EventRow({ event }: { event: DetectionEvent }) {
  const Icon = ICONS[event.event_type] ?? User;
  return (
    <li className="flex items-start gap-3 px-4 py-2.5">
      <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm">
          <span className="font-medium">{humanize(event.event_type)}</span>
          {" · "}
          {event.employee ? (
            <Link href={`/employees/${event.employee.id}`} className="hover:underline">
              {event.employee.full_name}
            </Link>
          ) : (
            <span className="text-muted-foreground">Unidentified</span>
          )}
          {isTestEvent(event) && (
            <span className="ml-2 rounded-sm border px-1 text-[10px] uppercase text-muted-foreground">Test</span>
          )}
        </p>
        <p className="truncate text-xs text-muted-foreground">
          {event.camera.name}
          {event.zone ? ` · ${event.zone.name}` : ""} · {fmtRelative(event.occurred_at)}
        </p>
      </div>
      {event.review_status === "PENDING_REVIEW" && <StatusBadge value="PENDING_REVIEW" label="Review" />}
    </li>
  );
}
