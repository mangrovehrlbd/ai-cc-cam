"use client";

import Link from "next/link";
import { useLayoutEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { DataTable, Pagination, type Column } from "@/components/common/data-table";
import { Field, FilterBar, FilterItem, SimpleSelect, enumOptions } from "@/components/common/form-controls";
import { PageHeader } from "@/components/common/page-header";
import { Confidence, StatusBadge } from "@/components/common/status-badge";
import { api } from "@/lib/api/client";
import type { Alert, Page } from "@/lib/api/types";
import { RequirePermission } from "@/lib/auth/auth-gate";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { ALERT_TYPES, fmtDateTime, fmtRelative, humanize } from "@/lib/format";
import { useAction } from "@/lib/hooks";

/** Confidence carried in the alert details, when the alert came from an AI detection. */
function alertConfidence(a: Alert): number | null {
  const d = (a.details ?? {}) as Record<string, unknown>;
  const v = d.identity_confidence ?? d.confidence;
  return typeof v === "number" ? v : null;
}

function AlertSheet({ alert, onClose }: { alert: Alert | null; onClose: () => void }) {
  const { can } = useAuth();
  const [note, setNote] = useState("");
  const review = useAction(
    (status: "ACKNOWLEDGED" | "RESOLVED" | "DISMISSED") =>
      api(`/alerts/${alert!.id}/review`, { method: "POST", body: { status, note: note || null } }),
    { success: "Alert updated", invalidate: [["alerts"], ["dashboard"]], onSuccess: () => (setNote(""), onClose()) },
  );
  const a = alert;
  const details = Object.entries((a?.details ?? {}) as Record<string, unknown>).filter(([, v]) => v !== null && typeof v !== "object");
  const active = a && (a.status === "OPEN" || a.status === "ACKNOWLEDGED");
  return (
    <Sheet open={!!a} onOpenChange={(o) => !o && onClose()}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-lg">
        {a && (
          <>
            <SheetHeader>
              <SheetTitle>{a.title}</SheetTitle>
              <SheetDescription>
                {humanize(a.alert_type)} · {fmtDateTime(a.triggered_at)}
              </SheetDescription>
            </SheetHeader>
            <div className="space-y-5 px-4 pb-6 text-sm">
              <div className="flex flex-wrap gap-2">
                <StatusBadge value={a.severity} label={`${humanize(a.severity)} severity`} />
                <StatusBadge value={a.status} />
              </div>
              <p>{a.message}</p>
              <dl className="grid grid-cols-[130px_1fr] gap-x-2 gap-y-1.5">
                <dt className="text-muted-foreground">Employee</dt>
                <dd>{a.employee ? <Link className="hover:underline" href={`/employees/${a.employee.id}`}>{a.employee.full_name}</Link> : "—"}</dd>
                <dt className="text-muted-foreground">Camera</dt>
                <dd>{a.camera?.name ?? "—"}</dd>
                <dt className="text-muted-foreground">AI confidence</dt>
                <dd>
                  <Confidence value={alertConfidence(a)} />
                </dd>
                {details.map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt className="text-muted-foreground">{humanize(k)}</dt>
                    <dd className="break-words">{String(v)}</dd>
                  </div>
                ))}
                {a.review_note && (
                  <>
                    <dt className="text-muted-foreground">Review note</dt>
                    <dd>{a.review_note}</dd>
                  </>
                )}
                {a.reviewed_at && (
                  <>
                    <dt className="text-muted-foreground">Reviewed</dt>
                    <dd>{fmtDateTime(a.reviewed_at)}</dd>
                  </>
                )}
              </dl>
              <p className="text-xs text-muted-foreground">
                Alerts are indicators generated from camera data. They require human review and are not disciplinary decisions.
              </p>
              {can(P.ALERTS_REVIEW) && active && (
                <div className="space-y-3 rounded-md border p-3">
                  <Field label="Review note">
                    {(id) => <Textarea id={id} rows={2} value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} />}
                  </Field>
                  <div className="flex flex-wrap gap-2">
                    {a.status === "OPEN" && (
                      <Button size="sm" variant="outline" onClick={() => review.mutate("ACKNOWLEDGED")} disabled={review.isPending}>
                        Mark as reviewed
                      </Button>
                    )}
                    <Button size="sm" onClick={() => review.mutate("RESOLVED")} disabled={review.isPending}>
                      Resolve
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => review.mutate("DISMISSED")} disabled={review.isPending}>
                      Dismiss as false alarm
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

function AlertsView() {
  const params = useSearchParams();
  const [type, setType] = useState("");
  const [severity, setSeverity] = useState("");
  const [status, setStatus] = useState("");
  const [activeOnly, setActiveOnly] = useState(true);
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Alert | null>(null);
  useLayoutEffect(() => () => setSelected(null), []);
  const reset = () => setPage(1);

  const query = useQuery({
    queryKey: ["alerts", "list", { type, severity, status, activeOnly, page }],
    queryFn: () =>
      api<Page<Alert>>("/alerts", {
        query: { alert_type: type, severity, status, active_only: activeOnly && !status ? true : undefined, page, page_size: 25 },
      }),
    placeholderData: keepPreviousData,
  });

  // open an alert linked from the dashboard (?id=...)
  const linkedId = params.get("id");
  const linked = useQuery({
    queryKey: ["alerts", linkedId],
    queryFn: () => api<Alert>(`/alerts/${linkedId}`),
    enabled: !!linkedId,
  });
  const [closedLink, setClosedLink] = useState<string | null>(null);
  const shown = selected ?? (linked.data && closedLink !== linkedId ? linked.data : null);

  const columns: Column<Alert>[] = [
    { key: "sev", header: "Severity", cell: (a) => <StatusBadge value={a.severity} /> },
    {
      key: "title",
      header: "Alert",
      cell: (a) => (
        <div className="max-w-md">
          <p className="truncate font-medium">{a.title}</p>
          <p className="truncate text-xs text-muted-foreground">{humanize(a.alert_type)}</p>
        </div>
      ),
    },
    { key: "who", header: "Employee / camera", cell: (a) => a.employee?.full_name ?? a.camera?.name ?? "—", hideOnMobile: true },
    { key: "conf", header: "AI confidence", cell: (a) => <Confidence value={alertConfidence(a)} />, hideOnMobile: true },
    { key: "time", header: "Triggered", cell: (a) => <span className="tabular">{fmtRelative(a.triggered_at)}</span> },
    { key: "status", header: "Status", cell: (a) => <StatusBadge value={a.status} /> },
  ];

  return (
    <>
      <PageHeader title="Alerts" description="Indicators for review: unknown people, unusual movement, prolonged absence, camera problems." />
      <div className="rounded-md border bg-card">
        <FilterBar>
          <FilterItem label="Type">
            <SimpleSelect value={type} onChange={(v) => (setType(v), reset())} allLabel="All types" options={enumOptions(ALERT_TYPES)} />
          </FilterItem>
          <FilterItem label="Severity">
            <SimpleSelect value={severity} onChange={(v) => (setSeverity(v), reset())} allLabel="Any" options={enumOptions(["HIGH", "MEDIUM", "LOW"])} />
          </FilterItem>
          <FilterItem label="Status">
            <SimpleSelect
              value={status}
              onChange={(v) => (setStatus(v), reset())}
              allLabel="Any"
              options={enumOptions(["OPEN", "ACKNOWLEDGED", "RESOLVED", "DISMISSED"])}
            />
          </FilterItem>
          <label className="flex items-center gap-2 pb-2 text-xs text-muted-foreground">
            <Checkbox checked={activeOnly && !status} disabled={!!status} onCheckedChange={(v) => (setActiveOnly(v === true), reset())} /> Active only
          </label>
        </FilterBar>
        <DataTable
          columns={columns}
          rows={query.data?.items}
          rowKey={(a) => a.id}
          isPending={query.isPending}
          error={query.error}
          onRetry={() => query.refetch()}
          onRowClick={setSelected}
        />
        {query.data && <Pagination page={query.data.page} pages={query.data.pages} total={query.data.total} onPage={setPage} />}
      </div>
      <AlertSheet
        alert={shown}
        onClose={() => {
          setSelected(null);
          setClosedLink(linkedId);
        }}
      />
    </>
  );
}

export default function AlertsPage() {
  return (
    <RequirePermission perms={[P.ALERTS_READ]}>
      <AlertsView />
    </RequirePermission>
  );
}
