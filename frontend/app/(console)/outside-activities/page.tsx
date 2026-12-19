"use client";

import { useLayoutEffect, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { DataTable, Pagination, type Column } from "@/components/common/data-table";
import { EmployeePicker } from "@/components/common/employee-picker";
import { Field, FilterBar, FilterItem, SimpleSelect, enumOptions } from "@/components/common/form-controls";
import { PageHeader } from "@/components/common/page-header";
import { StatusBadge } from "@/components/common/status-badge";
import { ComparisonTable } from "@/features/submissions/comparison";
import { api } from "@/lib/api/client";
import type { Page, Submission } from "@/lib/api/types";
import { RequirePermission } from "@/lib/auth/auth-gate";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { SUBMISSION_CATEGORIES, addDays, dayStartIso, fmtDateTime, fmtDuration, humanize, isoDate } from "@/lib/format";
import { useAction } from "@/lib/hooks";

const MATCH_STATUSES = ["NOT_STARTED", "AWAITING_EXIT", "OUT_AS_PLANNED", "MATCHED", "LATE_RETURN", "NO_EXIT_DETECTED", "NOT_APPLICABLE"];

function outsideSeconds(s: Submission): number | null {
  if (!s.actual_departure_at) return null;
  const end = s.actual_return_at ? new Date(s.actual_return_at) : null;
  return end ? (end.getTime() - new Date(s.actual_departure_at).getTime()) / 1000 : null;
}

function SubmissionSheet({ submission, onClose }: { submission: Submission | null; onClose: () => void }) {
  const { can } = useAuth();
  const [note, setNote] = useState("");
  const invalidate = [["submissions"]];
  const review = useAction(
    (decision: "APPROVED" | "REJECTED") =>
      api(`/submissions/${submission!.id}/review`, { method: "POST", body: { decision, note: note || null } }),
    { success: "Decision saved", invalidate, onSuccess: () => (setNote(""), onClose()) },
  );
  const compare = useAction(() => api(`/submissions/${submission!.id}/compare`, { method: "POST" }), {
    success: "Comparison refreshed",
    invalidate,
    onSuccess: onClose,
  });
  const s = submission;
  return (
    <Sheet open={!!s} onOpenChange={(o) => !o && onClose()}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-lg">
        {s && (
          <>
            <SheetHeader>
              <SheetTitle>{s.employee.full_name}</SheetTitle>
              <SheetDescription>
                {humanize(s.category)} · submitted {fmtDateTime(s.created_at)}
              </SheetDescription>
            </SheetHeader>
            <div className="space-y-5 px-4 pb-6 text-sm">
              <div className="flex flex-wrap gap-2">
                <StatusBadge value={s.status} />
                <StatusBadge value={s.match_status} />
              </div>
              <dl className="space-y-2">
                <div>
                  <dt className="text-xs text-muted-foreground">Reason</dt>
                  <dd>{s.reason}</dd>
                </div>
                <div>
                  <dt className="text-xs text-muted-foreground">Destination</dt>
                  <dd>{s.destination ?? "—"}</dd>
                </div>
                {s.note && (
                  <div>
                    <dt className="text-xs text-muted-foreground">Note</dt>
                    <dd>{s.note}</dd>
                  </div>
                )}
                {s.review_note && (
                  <div>
                    <dt className="text-xs text-muted-foreground">Reviewer note</dt>
                    <dd>{s.review_note}</dd>
                  </div>
                )}
              </dl>
              <div className="rounded-md border p-3">
                <div className="mb-2 flex items-center justify-between">
                  <p className="font-medium">Reported vs detected</p>
                  {can(P.SUBMISSIONS_REVIEW) && (
                    <Button variant="ghost" size="sm" onClick={() => compare.mutate(undefined)} disabled={compare.isPending}>
                      <RefreshCw /> Re-compare
                    </Button>
                  )}
                </div>
                <ComparisonTable s={s} />
              </div>
              {can(P.SUBMISSIONS_REVIEW) && s.status === "PENDING" && (
                <div className="space-y-3 rounded-md border p-3">
                  <Field label="Decision note">
                    {(id) => <Textarea id={id} rows={2} value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} />}
                  </Field>
                  <div className="flex gap-2">
                    <Button size="sm" onClick={() => review.mutate("APPROVED")} disabled={review.isPending}>
                      Approve
                    </Button>
                    <Button size="sm" variant="destructive" onClick={() => review.mutate("REJECTED")} disabled={review.isPending}>
                      Reject
                    </Button>
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

function OutsideActivities() {
  const [from, setFrom] = useState(isoDate(addDays(new Date(), -6)));
  const [to, setTo] = useState(isoDate());
  const [employee, setEmployee] = useState("");
  const [status, setStatus] = useState("");
  const [match, setMatch] = useState("");
  const [category, setCategory] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Submission | null>(null);
  useLayoutEffect(() => () => setSelected(null), []);
  const reset = () => setPage(1);

  const query = useQuery({
    queryKey: ["submissions", "list", { from, to, employee, status, match, category, page }],
    queryFn: () =>
      api<Page<Submission>>("/submissions", {
        query: {
          start: from ? dayStartIso(from) : undefined,
          end: to ? dayStartIso(isoDate(addDays(new Date(`${to}T00:00:00`), 1))) : undefined,
          employee_id: employee,
          status,
          match_status: match,
          category,
          page,
          page_size: 25,
        },
      }),
    placeholderData: keepPreviousData,
  });

  const columns: Column<Submission>[] = [
    {
      key: "employee",
      header: "Employee",
      cell: (s) => (
        <div>
          <p className="font-medium">{s.employee.full_name}</p>
          <p className="text-xs text-muted-foreground">{s.employee.employee_code}</p>
        </div>
      ),
    },
    {
      key: "reason",
      header: "Reason",
      cell: (s) => (
        <div className="max-w-56">
          <p>{humanize(s.category)}</p>
          <p className="truncate text-xs text-muted-foreground">{s.destination ?? s.reason}</p>
        </div>
      ),
    },
    { key: "dep", header: "Departure", cell: (s) => <span className="tabular">{fmtDateTime(s.departure_at)}</span>, hideOnMobile: true },
    { key: "ret", header: "Expected return", cell: (s) => <span className="tabular">{fmtDateTime(s.expected_return_at)}</span>, hideOnMobile: true },
    { key: "exit", header: "Actual exit", cell: (s) => <span className="tabular">{fmtDateTime(s.actual_departure_at)}</span>, hideOnMobile: true },
    { key: "back", header: "Actual return", cell: (s) => <span className="tabular">{fmtDateTime(s.actual_return_at)}</span>, hideOnMobile: true },
    { key: "dur", header: "Outside", cell: (s) => <span className="tabular">{fmtDuration(outsideSeconds(s))}</span> },
    { key: "match", header: "Comparison", cell: (s) => <StatusBadge value={s.match_status} /> },
    { key: "status", header: "Request", cell: (s) => <StatusBadge value={s.status} /> },
  ];

  return (
    <>
      <PageHeader
        title="Outside activities"
        description="Movement reasons submitted by employees, compared with camera-detected exits and returns. Differences need human review."
      />
      <div className="rounded-md border bg-card">
        <FilterBar>
          <FilterItem label="From">
            <Input type="date" value={from} max={to} onChange={(e) => (setFrom(e.target.value), reset())} />
          </FilterItem>
          <FilterItem label="To">
            <Input type="date" value={to} min={from} onChange={(e) => (setTo(e.target.value), reset())} />
          </FilterItem>
          <FilterItem label="Employee">
            <EmployeePicker value={employee} onChange={(v) => (setEmployee(v), reset())} />
          </FilterItem>
          <FilterItem label="Reason">
            <SimpleSelect value={category} onChange={(v) => (setCategory(v), reset())} allLabel="All reasons" options={enumOptions(SUBMISSION_CATEGORIES)} />
          </FilterItem>
          <FilterItem label="Request status">
            <SimpleSelect value={status} onChange={(v) => (setStatus(v), reset())} allLabel="Any" options={enumOptions(["PENDING", "APPROVED", "REJECTED", "CANCELLED"])} />
          </FilterItem>
          <FilterItem label="Comparison">
            <SimpleSelect value={match} onChange={(v) => (setMatch(v), reset())} allLabel="Any" options={enumOptions(MATCH_STATUSES)} />
          </FilterItem>
        </FilterBar>
        <DataTable
          columns={columns}
          rows={query.data?.items}
          rowKey={(s) => s.id}
          isPending={query.isPending}
          error={query.error}
          onRetry={() => query.refetch()}
          onRowClick={setSelected}
        />
        {query.data && <Pagination page={query.data.page} pages={query.data.pages} total={query.data.total} onPage={setPage} />}
      </div>
      <SubmissionSheet submission={selected} onClose={() => setSelected(null)} />
    </>
  );
}

export default function OutsideActivitiesPage() {
  return (
    <RequirePermission perms={[P.SUBMISSIONS_READ]}>
      <OutsideActivities />
    </RequirePermission>
  );
}
