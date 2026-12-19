"use client";

import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Input } from "@/components/ui/input";
import { DataTable, type Column } from "@/components/common/data-table";
import { FilterBar, FilterItem } from "@/components/common/form-controls";
import { PageHeader } from "@/components/common/page-header";
import { StatusBadge } from "@/components/common/status-badge";
import { api } from "@/lib/api/client";
import type { OwnMovement } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-provider";
import { addDays, fmtDate, fmtDuration, fmtTime, humanize, isoDate } from "@/lib/format";
import { NoEmployeeLink } from "@/features/portal/no-link";

const columns: Column<OwnMovement>[] = [
  { key: "date", header: "Date", cell: (m) => fmtDate(m.started_at) },
  {
    key: "type",
    header: "Movement",
    cell: (m) => (
      <span>
        {humanize(m.session_type)}
        {m.zone_name && <span className="text-muted-foreground"> · {m.zone_name}</span>}
      </span>
    ),
  },
  { key: "from", header: "From", cell: (m) => <span className="tabular">{fmtTime(m.started_at)}</span> },
  { key: "to", header: "To", cell: (m) => <span className="tabular">{m.ended_at ? fmtTime(m.ended_at) : "Ongoing"}</span> },
  { key: "dur", header: "Duration", cell: (m) => <span className="tabular">{fmtDuration(m.duration_seconds)}</span> },
  {
    key: "status",
    header: "Status",
    cell: (m) => (
      <span className="flex items-center gap-1.5">
        <StatusBadge value={m.status} />
        {m.is_corrected && <span className="text-xs text-muted-foreground">corrected</span>}
      </span>
    ),
    hideOnMobile: true,
  },
];

export default function MyMovementsPage() {
  const { user } = useAuth();
  const [start, setStart] = useState(isoDate(addDays(new Date(), -6)));
  const [end, setEnd] = useState(isoDate());
  const query = useQuery({
    queryKey: ["me", "movements", start, end],
    queryFn: () => api<OwnMovement[]>("/auth/me/movements", { query: { start_date: start, end_date: end } }),
    placeholderData: keepPreviousData,
    enabled: !!user?.employee_id,
  });
  const outside = (query.data ?? []).filter((m) => m.session_type === "OUTSIDE");
  const outsideSec = outside.reduce((t, m) => t + (m.duration_seconds ?? 0), 0);

  if (!user?.employee_id) return <NoEmployeeLink />;
  return (
    <>
      <PageHeader title="My movements" description="Entries, exits and time outside recorded for you. Up to 31 days at a time." />
      <div className="rounded-md border bg-card">
        <FilterBar>
          <FilterItem label="From">
            <Input type="date" value={start} max={end} onChange={(e) => setStart(e.target.value)} />
          </FilterItem>
          <FilterItem label="To">
            <Input type="date" value={end} min={start} max={isoDate()} onChange={(e) => setEnd(e.target.value)} />
          </FilterItem>
          {query.data && (
            <p className="ml-auto pb-2 text-xs text-muted-foreground">
              Outside {outside.length} {outside.length === 1 ? "time" : "times"} · {fmtDuration(outsideSec)} in total
            </p>
          )}
        </FilterBar>
        <DataTable
          columns={columns}
          rows={query.data}
          rowKey={(m) => m.id}
          isPending={query.isPending}
          error={query.error}
          onRetry={() => query.refetch()}
          empty="No movements recorded in this period"
        />
      </div>
      <p className="text-xs text-muted-foreground">
        If something looks wrong, contact your supervisor. Records can be corrected after review.
      </p>
    </>
  );
}
