"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { EnrolFaceDialog } from "@/features/employees/enrol-face-dialog";
import { ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { Field } from "@/components/common/form-controls";
import { EmptyState, QueryState } from "@/components/common/states";
import { StatusBadge } from "@/components/common/status-badge";
import { api } from "@/lib/api/client";
import type { FaceProfile } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { fmtDateTime, fmtPercent } from "@/lib/format";
import { useAction } from "@/lib/hooks";

/**
 * Face enrolment. Consent is recorded here; photos are then sent (webcam or upload) through the authenticated proxy
 * to the AI engine, which builds the template in memory. The template never reaches the browser.
 */
export function FaceProfiles({ employeeId, active }: { employeeId: string; active: boolean }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: ["employees", employeeId, "face-profiles"],
    queryFn: () => api<FaceProfile[]>(`/employees/${employeeId}/face-profiles`),
    enabled: can(P.BIOMETRICS_READ),
  });
  const [consent, setConsent] = useState(false);
  const [docRef, setDocRef] = useState("");
  const [notes, setNotes] = useState("");
  const [revokeReason, setRevokeReason] = useState("");
  const invalidate = [["employees", employeeId, "face-profiles"]];

  const record = useAction(
    () =>
      api(`/employees/${employeeId}/face-profiles`, {
        method: "POST",
        body: { consent_obtained: consent, consent_document_ref: docRef || null, notes: notes || null },
      }),
    {
      success: "Consent recorded. Enrol the face on the AI engine to activate it.",
      invalidate,
      onSuccess: () => {
        setConsent(false);
        setDocRef("");
        setNotes("");
      },
    },
  );
  const revoke = useAction(
    (id: string) => api(`/face-profiles/${id}/revoke`, { method: "POST", body: { reason: revokeReason } }),
    { success: "Face profile revoked; the engine deletes its template at the next sync", invalidate, onSuccess: () => setRevokeReason("") },
  );

  if (!can(P.BIOMETRICS_READ)) return <EmptyState title="You do not have access to biometric data" />;
  const current = query.data?.find((p) => p.status === "PENDING" || p.status === "ENROLLED");

  return (
    <div className="divide-y">
      <QueryState
        query={query}
        isEmpty={(d) => d.length === 0}
        empty={<EmptyState icon={ShieldCheck} title="Not enrolled" description="Face recognition is used only after consent is recorded." />}
      >
        {(profiles) => (
          <ul className="divide-y">
            {profiles.map((p) => (
              <li key={p.id} className="flex flex-wrap items-start justify-between gap-3 px-4 py-3 text-sm">
                <div className="space-y-0.5">
                  <div className="flex items-center gap-2">
                    <StatusBadge value={p.status} />
                    <span className="text-xs text-muted-foreground">Consent recorded {fmtDateTime(p.consent_recorded_at)}</span>
                  </div>
                  {p.status === "ENROLLED" && (
                    <p className="text-xs text-muted-foreground">
                      Enrolled {fmtDateTime(p.enrolled_at)} · {p.sample_count ?? "—"} samples · quality {fmtPercent(p.quality_score)} ·{" "}
                      {p.model_name} {p.model_version}
                    </p>
                  )}
                  {p.status === "PENDING" && (
                    <div className="space-y-1.5">
                      <p className="text-xs text-muted-foreground">Consent recorded. Add photos to finish enrolment.</p>
                      {can(P.BIOMETRICS_MANAGE) && (
                        <EnrolFaceDialog profileId={p.id} onDone={() => qc.invalidateQueries({ queryKey: ["employees", employeeId, "face-profiles"] })} />
                      )}
                    </div>
                  )}
                  {p.failure_reason && <p className="text-xs text-brand">Failed: {p.failure_reason}</p>}
                  {p.revoked_reason && <p className="text-xs text-muted-foreground">Revoked: {p.revoked_reason}</p>}
                </div>
                {(p.status === "PENDING" || p.status === "ENROLLED") && can(P.BIOMETRICS_MANAGE) && (
                  <div className="flex items-end gap-2">
                    <Input
                      className="h-8 w-56"
                      placeholder="Reason for revoking"
                      value={revokeReason}
                      onChange={(e) => setRevokeReason(e.target.value)}
                      aria-label="Reason for revoking"
                    />
                    <ConfirmDialog
                      trigger={
                        <Button variant="destructive" size="sm" disabled={!revokeReason.trim()}>
                          Revoke
                        </Button>
                      }
                      title="Revoke face profile?"
                      description="Face recognition stops for this employee and the AI engine deletes the template at its next sync."
                      confirmLabel="Revoke"
                      destructive
                      onConfirm={() => revoke.mutate(p.id)}
                    />
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </QueryState>
      {!current && active && can(P.BIOMETRICS_MANAGE) && (
        <form
          className="grid gap-3 p-4 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            record.mutate(undefined);
          }}
        >
          <p className="text-sm font-medium sm:col-span-2">Record consent for face enrolment</p>
          <Field label="Consent document reference" hint="Signed form number or file location">
            {(id, d) => <Input id={id} aria-describedby={d} value={docRef} onChange={(e) => setDocRef(e.target.value)} maxLength={500} />}
          </Field>
          <Field label="Notes">
            {(id) => <Textarea id={id} rows={1} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={1000} />}
          </Field>
          <label className="flex items-start gap-2 text-sm sm:col-span-2">
            <Checkbox checked={consent} onCheckedChange={(v) => setConsent(v === true)} className="mt-0.5" />
            <span>The employee has given informed, written consent to face recognition for movement monitoring.</span>
          </label>
          <div className="sm:col-span-2">
            <Button type="submit" disabled={!consent || record.isPending}>
              Record consent
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}
