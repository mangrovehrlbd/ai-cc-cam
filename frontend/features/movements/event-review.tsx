"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ImageIcon } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { EmployeePicker } from "@/components/common/employee-picker";
import { Field } from "@/components/common/form-controls";
import { isTestEvent } from "@/components/common/event-row";
import { Confidence, StatusBadge } from "@/components/common/status-badge";
import { api, errorMessage } from "@/lib/api/client";
import type { DetectionEvent } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { fmtDateTime, humanize } from "@/lib/format";
import { useAction } from "@/lib/hooks";

type Correction = { id: string; action: string; reason: string; created_at: string };

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[130px_1fr] gap-2 py-1.5 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words">{children ?? "—"}</dd>
    </div>
  );
}

/** Detail + human review of one AI detection. The original AI result is never overwritten. */
export function EventReviewSheet({ event, onClose }: { event: DetectionEvent | null; onClose: () => void }) {
  const { can } = useAuth();
  const [note, setNote] = useState("");
  const [employeeId, setEmployeeId] = useState("");
  const corrections = useQuery({
    queryKey: ["events", event?.id, "corrections"],
    queryFn: () => api<Correction[]>(`/events/${event!.id}/corrections`),
    enabled: !!event,
  });
  const review = useAction(
    (decision: "VERIFIED" | "REJECTED") =>
      api(`/events/${event!.id}/review`, {
        method: "POST",
        body: { decision, note, employee_id: decision === "VERIFIED" ? employeeId || event!.employee_id || null : null },
      }),
    {
      success: "Review saved",
      invalidate: [["events"], ["dashboard"], ["sessions"]],
      onSuccess: () => {
        setNote("");
        setEmployeeId("");
        onClose();
      },
    },
  );
  const openEvidence = async () => {
    try {
      const link = await api<{ url: string }>(`/events/${event!.id}/evidence-link`, { method: "POST" });
      window.open(link.url, "_blank", "noopener,noreferrer");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const meta = (event?.metadata ?? {}) as Record<string, unknown>;
  return (
    <Sheet open={!!event} onOpenChange={(o) => !o && onClose()}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-lg">
        {event && (
          <>
            <SheetHeader>
              <SheetTitle>
                {humanize(event.event_type)}
                {isTestEvent(event) && <span className="ml-2 rounded-sm border px-1 text-[10px] uppercase text-muted-foreground">Test</span>}
              </SheetTitle>
              <SheetDescription>{fmtDateTime(event.occurred_at)}</SheetDescription>
            </SheetHeader>
            <div className="space-y-5 px-4 pb-6">
              <dl className="divide-y">
                <Row label="Review status">
                  <StatusBadge value={event.review_status} />
                </Row>
                <Row label="Employee">
                  {event.employee ? `${event.employee.full_name} (${event.employee.employee_code})` : "Unidentified"}
                </Row>
                <Row label="Identity confidence">
                  <Confidence value={event.identity_confidence} />
                </Row>
                <Row label="Detection confidence">
                  <Confidence value={event.confidence} />
                </Row>
                <Row label="Camera">{event.camera.name}</Row>
                <Row label="Zone">{event.zone?.name}</Row>
                <Row label="Track">{event.tracking_id}</Row>
                {typeof meta.direction_certainty === "string" && <Row label="Direction certainty">{humanize(meta.direction_certainty)}</Row>}
                {typeof meta.identity_status === "string" && <Row label="Engine identity">{humanize(meta.identity_status)}</Row>}
                {event.review_note && <Row label="Review note">{event.review_note}</Row>}
                {event.reviewed_at && <Row label="Reviewed">{fmtDateTime(event.reviewed_at)}</Row>}
              </dl>
              {event.has_evidence && can(P.EVIDENCE_READ) && (
                <Button variant="outline" size="sm" onClick={openEvidence}>
                  <ImageIcon /> View evidence snapshot
                </Button>
              )}
              {can(P.EVENTS_REVIEW) && event.event_type !== "CAMERA_DISCONNECTED" && (
                <div className="space-y-3 rounded-md border p-3">
                  <p className="text-sm font-medium">{event.review_status === "PENDING_REVIEW" ? "Review" : "Correct this record"}</p>
                  <p className="text-xs text-muted-foreground">
                    Verify only when you are certain who this is. Rejected detections are kept for audit but excluded from records.
                  </p>
                  <Field label="Assign employee" hint={event.employee ? "Leave empty to confirm the suggested employee" : "Required to verify an identity"}>
                    {(id) => <EmployeePicker id={id} value={employeeId} onChange={setEmployeeId} placeholder={event.employee?.full_name ?? "Choose employee"} />}
                  </Field>
                  <Field label="Note" required>
                    {(id) => <Textarea id={id} rows={2} value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} />}
                  </Field>
                  <div className="flex gap-2">
                    <Button size="sm" disabled={!note.trim() || review.isPending} onClick={() => review.mutate("VERIFIED")}>
                      Verify
                    </Button>
                    <Button size="sm" variant="destructive" disabled={!note.trim() || review.isPending} onClick={() => review.mutate("REJECTED")}>
                      Reject
                    </Button>
                  </div>
                </div>
              )}
              {!!corrections.data?.length && (
                <div>
                  <p className="mb-1 text-sm font-medium">Correction history</p>
                  <ul className="space-y-1 text-xs text-muted-foreground">
                    {corrections.data.map((c) => (
                      <li key={c.id}>
                        {fmtDateTime(c.created_at)} · {humanize(c.action)} · {c.reason}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}
