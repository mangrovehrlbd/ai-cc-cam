"use client";

import { useForm, Controller } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Info, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { Field, SimpleSelect, enumOptions } from "@/components/common/form-controls";
import { StatusBadge } from "@/components/common/status-badge";
import { api } from "@/lib/api/client";
import type { Submission } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-provider";
import { SUBMISSION_CATEGORIES, fmtDateTime, fmtTime, fromLocalInput, humanize, toLocalInput } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { ComparisonTable } from "@/features/submissions/comparison";

export const OWN_SUBMISSIONS_KEY = ["submissions", "own"];

const schema = z
  .object({
    category: z.enum(SUBMISSION_CATEGORIES),
    reason: z.string().trim().min(1, "Describe the reason").max(1000),
    destination: z.string().max(255),
    departure_at: z.string().min(1, "Required"),
    expected_return_at: z.string().min(1, "Required"),
    note: z.string().max(2000),
  })
  .superRefine((v, ctx) => {
    if (!v.departure_at || !v.expected_return_at) return;
    const ms = new Date(v.expected_return_at).getTime() - new Date(v.departure_at).getTime();
    if (ms <= 0) ctx.addIssue({ code: "custom", path: ["expected_return_at"], message: "Must be after departure" });
    else if (ms > 24 * 3600_000) ctx.addIssue({ code: "custom", path: ["expected_return_at"], message: "A request cannot exceed 24 hours" });
  });
type Values = z.infer<typeof schema>;

function defaults(): Values {
  const now = new Date();
  now.setSeconds(0, 0);
  return {
    category: "CLIENT_MEETING",
    reason: "",
    destination: "",
    departure_at: toLocalInput(now.toISOString()),
    expected_return_at: toLocalInput(new Date(now.getTime() + 3600_000).toISOString()),
    note: "",
  };
}

/** Lets an employee tell the office in advance why and for how long they will be outside. */
export function SubmitMovementForm() {
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: defaults() });
  const save = useAction(
    (v: Values) =>
      api<Submission>("/submissions", {
        method: "POST",
        body: {
          category: v.category,
          reason: v.reason,
          destination: v.destination || null,
          note: v.note || null,
          departure_at: fromLocalInput(v.departure_at),
          expected_return_at: fromLocalInput(v.expected_return_at),
        },
      }),
    { success: "Request submitted", invalidate: [OWN_SUBMISSIONS_KEY], onSuccess: () => form.reset(defaults()) },
  );
  const { errors } = form.formState;
  return (
    <form className="grid gap-4 p-4 sm:grid-cols-2" onSubmit={form.handleSubmit((v) => save.mutate(v))} noValidate>
      <Field label="Reason category" required>
        {(id) => (
          <Controller
            control={form.control}
            name="category"
            render={({ field }) => <SimpleSelect id={id} value={field.value} onChange={field.onChange} options={enumOptions(SUBMISSION_CATEGORIES)} />}
          />
        )}
      </Field>
      <Field label="Destination" error={errors.destination?.message}>
        {(id) => <Input id={id} placeholder="e.g. Client office, Gulshan" {...form.register("destination")} />}
      </Field>
      <Field label="Departure" required error={errors.departure_at?.message}>
        {(id) => <Input id={id} type="datetime-local" {...form.register("departure_at")} />}
      </Field>
      <Field label="Expected return" required error={errors.expected_return_at?.message}>
        {(id) => <Input id={id} type="datetime-local" {...form.register("expected_return_at")} />}
      </Field>
      <Field label="Reason" required error={errors.reason?.message} className="sm:col-span-2">
        {(id) => <Textarea id={id} rows={2} {...form.register("reason")} />}
      </Field>
      <Field label="Note" error={errors.note?.message} className="sm:col-span-2">
        {(id) => <Textarea id={id} rows={2} placeholder="Optional" {...form.register("note")} />}
      </Field>
      <div className="flex items-center justify-between gap-2 sm:col-span-2">
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Info className="size-3.5" /> Your supervisor will review the request.
        </p>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Loader2 className="animate-spin" />} Submit request
        </Button>
      </div>
    </form>
  );
}

export function CancelRequest({ s }: { s: Submission }) {
  const cancel = useAction(() => api(`/submissions/${s.id}/cancel`, { method: "POST" }), {
    success: "Request cancelled",
    invalidate: [OWN_SUBMISSIONS_KEY],
  });
  if (s.status !== "PENDING" && s.status !== "APPROVED") return null;
  return (
    <ConfirmDialog
      trigger={
        <Button variant="ghost" size="sm" disabled={cancel.isPending}>
          Cancel
        </Button>
      }
      title="Cancel this request?"
      description="The request is withdrawn. You can submit a new one at any time."
      confirmLabel="Cancel request"
      destructive
      onConfirm={() => cancel.mutate(undefined)}
    />
  );
}

/** One own request, with reported vs detected comparison when available. */
export function RequestCard({ s, detailed }: { s: Submission; detailed?: boolean }) {
  const { user } = useAuth();
  const byOther = s.submitted_by_id && s.submitted_by_id !== user?.id;
  return (
    <div className="space-y-3 px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="text-sm font-medium">
            {humanize(s.category)}
            {s.destination && <span className="font-normal text-muted-foreground"> · {s.destination}</span>}
          </p>
          <p className="text-xs text-muted-foreground tabular">
            {fmtDateTime(s.departure_at)} – {fmtTime(s.expected_return_at)}
            {byOther && " · submitted on your behalf"}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <StatusBadge value={s.status} />
          {s.status !== "CANCELLED" && s.status !== "REJECTED" && <StatusBadge value={s.match_status} />}
          <CancelRequest s={s} />
        </div>
      </div>
      <p className="text-sm">{s.reason}</p>
      {s.review_note && (
        <p className="rounded-sm bg-muted px-3 py-2 text-xs">
          <span className="font-medium">Reviewer note:</span> {s.review_note}
        </p>
      )}
      {detailed && (s.actual_departure_at || s.actual_return_at) && <ComparisonTable s={s} />}
    </div>
  );
}
