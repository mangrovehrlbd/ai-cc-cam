"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Input } from "@/components/ui/input";
import { FilterBar, FilterItem } from "@/components/common/form-controls";
import { EmptyState, QueryState } from "@/components/common/states";
import { Confidence, StatusBadge } from "@/components/common/status-badge";
import { api } from "@/lib/api/client";
import type { TimelineItem } from "@/lib/api/types";
import { addDays, fmtDateTime, fmtDuration, humanize, isoDate } from "@/lib/format";

/** Chronological detection events and movement sessions of one employee (max 31 days). */
export function EmployeeTimeline({ employeeId }: { employeeId: string }) {
  const [start, setStart] = useState(isoDate(addDays(new Date(), -6)));
  const [end, setEnd] = useState(isoDate());
  const invalid = !start || !end || end < start || (new Date(end).getTime() - new Date(start).getTime()) / 86400000 > 31;

  const query = useQuery({
    queryKey: ["timeline", employeeId, start, end],
    queryFn: () =>
      api<TimelineItem[]>(`/employees/${employeeId}/timeline`, { query: { start_date: start, end_date: end } }).then((items) =>
        [...items].sort((a, b) => (b.at ?? "").localeCompare(a.at ?? "")),
      ),
    enabled: !invalid,
  });

  const outsideSeconds = (query.data ?? [])
    .filter((i) => i.kind === "SESSION" && i.session?.session_type === "OUTSIDE" && i.session.status !== "VOID")
    .reduce((sum, i) => sum + (i.session?.duration_seconds ?? 0), 0);

  return (
    <div>
      <FilterBar>
        <FilterItem label="From">
          <Input type="date" value={start} max={end} onChange={(e) => setStart(e.target.value)} />
        </FilterItem>
        <FilterItem label="To">
          <Input type="date" value={end} min={start} onChange={(e) => setEnd(e.target.value)} />
        </FilterItem>
        {query.data && (
          <p className="ml-auto pb-2 text-xs text-muted-foreground">
            Recorded time outside: <span className="font-medium text-foreground">{fmtDuration(outsideSeconds)}</span>
          </p>
        )}
      </FilterBar>
      {invalid ? (
        <EmptyState title="Choose a valid range" description="The range can be at most 31 days." />
      ) : (
        <QueryState query={query} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No movement recorded in this period" />}>
          {(items) => (
            <ol className="divide-y">
              {items.map((item, i) =>
                item.kind === "SESSION" && item.session ? (
                  <li key={`s-${item.session.id}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2.5 text-sm">
                    <span className="w-40 shrink-0 text-xs text-muted-foreground tabular">{fmtDateTime(item.at)}</span>
                    <span className="font-medium">
                      {item.session.session_type === "OUTSIDE" ? "Outside premises" : `In ${item.session.zone?.name ?? "zone"}`}
                    </span>
                    <span className="tabular">{fmtDuration(item.session.duration_seconds)}</span>
                    <StatusBadge value={item.session.status} />
                    {item.session.is_corrected && <StatusBadge value="INFO" label="Corrected" />}
                    {item.session.flags.map((f) => (
                      <StatusBadge key={f} value="INCOMPLETE" label={humanize(f)} />
                    ))}
                  </li>
                ) : item.event ? (
                  <li key={`e-${item.event.id}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2.5 text-sm">
                    <span className="w-40 shrink-0 text-xs text-muted-foreground tabular">{fmtDateTime(item.at)}</span>
                    <span>{humanize(item.event.event_type)}</span>
                    <span className="text-xs text-muted-foreground">
                      {item.event.camera.name}
                      {item.event.zone ? ` · ${item.event.zone.name}` : ""}
                    </span>
                    <Confidence value={item.event.identity_confidence ?? item.event.confidence} />
                    <StatusBadge value={item.event.review_status} />
                  </li>
                ) : (
                  <li key={i} />
                ),
              )}
            </ol>
          )}
        </QueryState>
      )}
    </div>
  );
}
