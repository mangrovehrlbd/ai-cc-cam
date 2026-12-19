"use client";

import Link from "next/link";
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ColumnChart, RankChart } from "@/components/common/charts";
import { EventRow } from "@/components/common/event-row";
import { PageHeader, Section } from "@/components/common/page-header";
import { StatCard } from "@/components/common/stat-card";
import { EmptyState, QueryState } from "@/components/common/states";
import { StatusBadge } from "@/components/common/status-badge";
import { api } from "@/lib/api/client";
import type { Alert, Camera, DashboardSummary, DetectionEvent, MovementSession, Page, Presence } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { dayStartIso, fmtDate, fmtRelative, humanize, isoDate } from "@/lib/format";

function useToday() {
  return useMemo(() => isoDate(), []);
}

function EntryExitChart() {
  const today = useToday();
  const start = dayStartIso(today);
  const fetchType = (type: string) =>
    api<Page<DetectionEvent>>("/events", { query: { event_type: type, start, page_size: 200 } });
  const query = useQuery({
    queryKey: ["dashboard", "entry-exit", today],
    queryFn: async () => {
      const [entries, exits] = await Promise.all([fetchType("ENTRY_DETECTED"), fetchType("EXIT_DETECTED")]);
      const hours = Array.from({ length: 24 }, (_, h) => ({ hour: `${String(h).padStart(2, "0")}:00`, entries: 0, exits: 0 }));
      entries.items.forEach((e) => hours[new Date(e.occurred_at).getHours()].entries++);
      exits.items.forEach((e) => hours[new Date(e.occurred_at).getHours()].exits++);
      const nonEmpty = hours.findIndex((h) => h.entries || h.exits);
      const from = nonEmpty === -1 ? 7 : Math.min(nonEmpty, 7);
      const to = Math.max(new Date().getHours() + 1, 19);
      return { rows: hours.slice(from, to), total: entries.total + exits.total, truncated: entries.total > 200 || exits.total > 200 };
    },
  });
  return (
    <Section title="Entry / exit activity" description="Detections per hour today, including events awaiting review">
      <div className="p-4">
        <QueryState query={query} isEmpty={(d) => d.total === 0} empty={<EmptyState title="No entry or exit detections today" />}>
          {(d) => (
            <>
              <ColumnChart
                data={d.rows}
                xKey="hour"
                series={[
                  { key: "entries", label: "Entries", color: "var(--chart-1)" },
                  { key: "exits", label: "Exits", color: "var(--chart-2)" },
                ]}
              />
              {d.truncated && <p className="mt-2 text-xs text-muted-foreground">Showing the latest 200 events of each type.</p>}
            </>
          )}
        </QueryState>
      </div>
    </Section>
  );
}

function OutsideOverview() {
  const today = useToday();
  const query = useQuery({
    queryKey: ["dashboard", "sessions", today],
    queryFn: () =>
      api<Page<MovementSession>>("/movements/sessions", {
        query: { session_type: "OUTSIDE", start: dayStartIso(today), page_size: 200 },
      }),
  });
  const rows = useMemo(() => {
    const per = new Map<string, { name: string; minutes: number; open: boolean }>();
    for (const s of query.data?.items ?? []) {
      if (s.status === "VOID") continue;
      const secs =
        s.duration_seconds ??
        (s.status === "OPEN" && s.started_at ? (query.dataUpdatedAt - new Date(s.started_at).getTime()) / 1000 : 0);
      const cur = per.get(s.employee_id) ?? { name: s.employee.full_name, minutes: 0, open: false };
      cur.minutes += Math.round(secs / 60);
      cur.open ||= s.status === "OPEN";
      per.set(s.employee_id, cur);
    }
    return [...per.values()].sort((a, b) => b.minutes - a.minutes).slice(0, 8);
  }, [query.data, query.dataUpdatedAt]);
  return (
    <Section
      title="Outside duration today"
      description="Minutes outside per employee (top 8). Not a judgement on its own."
      actions={
        <Button variant="ghost" size="sm" asChild>
          <Link href="/movement-logs?tab=sessions">
            Details <ArrowRight />
          </Link>
        </Button>
      }
    >
      <div className="p-4">
        <QueryState query={query} isEmpty={() => rows.length === 0} empty={<EmptyState title="Nobody has left the premises today" />}>
          {() => <RankChart data={rows} labelKey="name" valueKey="minutes" valueLabel="Minutes outside" color="var(--chart-2)" />}
        </QueryState>
      </div>
    </Section>
  );
}

function ZoneDistribution() {
  const query = useQuery({
    queryKey: ["presence", "all"],
    queryFn: () => api<Presence[]>("/movements/presence"),
  });
  const rows = useMemo(() => {
    const counts = new Map<string, number>();
    for (const p of query.data ?? []) {
      const key =
        p.presence_status === "INSIDE" ? (p.current_zone?.name ?? "Inside (zone unknown)") : humanize(p.presence_status);
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return [...counts.entries()].map(([zone, employees]) => ({ zone, employees })).sort((a, b) => b.employees - a.employees);
  }, [query.data]);
  return (
    <Section title="Zone distribution" description="Where active employees were last detected">
      <div className="p-4">
        <QueryState query={query} isEmpty={() => rows.length === 0} empty={<EmptyState title="No active employees" />}>
          {() => <RankChart data={rows} labelKey="zone" valueKey="employees" valueLabel="Employees" />}
        </QueryState>
      </div>
    </Section>
  );
}

function RecentEvents() {
  const query = useQuery({
    queryKey: ["events", "recent"],
    queryFn: () => api<DetectionEvent[]>("/dashboard/recent-events", { query: { limit: 8 } }),
  });
  return (
    <Section
      title="Recent movement events"
      actions={
        <Button variant="ghost" size="sm" asChild>
          <Link href="/movement-logs">
            All events <ArrowRight />
          </Link>
        </Button>
      }
    >
      <QueryState query={query} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No detection events yet" />}>
        {(events) => (
          <ul className="divide-y">
            {events.map((e) => (
              <EventRow key={e.id} event={e} />
            ))}
          </ul>
        )}
      </QueryState>
    </Section>
  );
}

function RecentAlerts() {
  const query = useQuery({
    queryKey: ["alerts", "recent"],
    queryFn: () => api<Page<Alert>>("/alerts", { query: { active_only: true, page_size: 6 } }),
  });
  return (
    <Section
      title="Active alerts"
      actions={
        <Button variant="ghost" size="sm" asChild>
          <Link href="/alerts">
            All alerts <ArrowRight />
          </Link>
        </Button>
      }
    >
      <QueryState query={query} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No active alerts" />}>
        {(d) => (
          <ul className="divide-y">
            {d.items.map((a) => (
              <li key={a.id}>
                <Link href={`/alerts?id=${a.id}`} className="flex items-start justify-between gap-3 px-4 py-2.5 hover:bg-muted/40">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{a.title}</p>
                    <p className="truncate text-xs text-muted-foreground">
                      {a.employee?.full_name ?? a.camera?.name ?? "System"} · {fmtRelative(a.triggered_at)}
                    </p>
                  </div>
                  <StatusBadge value={a.severity} />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </QueryState>
    </Section>
  );
}

function CameraHealth() {
  const query = useQuery({
    queryKey: ["cameras", "dashboard"],
    queryFn: () => api<Camera[]>("/dashboard/cameras"),
  });
  return (
    <Section
      title="Camera health"
      actions={
        <Button variant="ghost" size="sm" asChild>
          <Link href="/cameras">
            Manage <ArrowRight />
          </Link>
        </Button>
      }
    >
      <QueryState query={query} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No cameras registered" />}>
        {(cams) => (
          <ul className="divide-y">
            {cams.map((c) => (
              <li key={c.id}>
                <Link href={`/cameras/${c.id}`} className="flex items-center justify-between gap-3 px-4 py-2.5 hover:bg-muted/40">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{c.name}</p>
                    <p className="truncate text-xs text-muted-foreground">
                      {c.zone?.name ?? "No zone"} · last heartbeat {fmtRelative(c.last_heartbeat_at)}
                    </p>
                  </div>
                  {c.is_enabled ? <StatusBadge value={c.connection_status} /> : <StatusBadge value="INACTIVE" label="Disabled" />}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </QueryState>
    </Section>
  );
}

export default function DashboardPage() {
  const { can } = useAuth();
  const summary = useQuery({
    queryKey: ["dashboard", "summary"],
    queryFn: () => api<DashboardSummary>("/dashboard/summary"),
    refetchInterval: 60_000,
  });
  const s = summary.data;
  const loading = summary.isPending;
  const online = s?.cameras.by_status.ONLINE ?? 0;
  const disconnected = (s?.cameras.by_status.OFFLINE ?? 0) + (s?.cameras.by_status.DEGRADED ?? 0);

  return (
    <>
      <PageHeader
        title="Dashboard"
        description={s ? `Today, ${fmtDate(s.date)} · updated ${fmtRelative(s.generated_at)}` : "Today's overview"}
      />
      {summary.isError && (
        <p role="alert" className="rounded-md border border-brand/30 bg-brand/5 px-3 py-2 text-sm text-brand">
          Summary unavailable. Check the backend connection.
        </p>
      )}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-8">
        <StatCard label="Registered employees" value={s?.employees.total_registered} hint={s && `${s.employees.active} active`} href="/employees" loading={loading} />
        <StatCard label="Currently inside" value={s?.employees.currently_inside} loading={loading} />
        <StatCard label="Currently outside" value={s?.employees.currently_outside} hint="Left today, not yet back" loading={loading} />
        <StatCard label="Entries today" value={s?.today.entries} hint="Verified or auto-accepted" loading={loading} />
        <StatCard label="Exits today" value={s?.today.exits} hint="Verified or auto-accepted" loading={loading} />
        <StatCard label="Active alerts" value={s?.alerts.active_total} tone="alert" href="/alerts" loading={loading} />
        <StatCard label="Connected cameras" value={online} hint={s && `of ${s.cameras.enabled} enabled`} href="/cameras" loading={loading} />
        <StatCard label="Disconnected cameras" value={disconnected} tone="alert" href="/cameras" loading={loading} />
      </div>
      {s && s.today.pending_review_events > 0 && can(P.EVENTS_REVIEW) && (
        <Link
          href="/movement-logs?review_status=PENDING_REVIEW"
          className="flex items-center justify-between rounded-md border bg-background px-4 py-2.5 text-sm hover:bg-muted/40"
        >
          <span>
            <span className="font-medium tabular">{s.today.pending_review_events}</span> detection
            {s.today.pending_review_events === 1 ? "" : "s"} today need human review
            {s.today.unknown_person_detections > 0 && ` (${s.today.unknown_person_detections} unknown person)`}
          </span>
          <ArrowRight className="size-4" />
        </Link>
      )}
      <div className="grid gap-4 xl:grid-cols-3">
        <div className="xl:col-span-2">{can(P.EVENTS_READ) && <EntryExitChart />}</div>
        {can(P.MOVEMENTS_READ) && <ZoneDistribution />}
      </div>
      <div className="grid gap-4 xl:grid-cols-3">
        {can(P.MOVEMENTS_READ) && <OutsideOverview />}
        {can(P.EVENTS_READ) && <RecentEvents />}
        <div className="space-y-4">
          {can(P.ALERTS_READ) && <RecentAlerts />}
          <CameraHealth />
        </div>
      </div>
    </>
  );
}
