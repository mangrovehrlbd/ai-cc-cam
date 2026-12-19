"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { PageHeader, Section } from "@/components/common/page-header";
import { EmptyState, QueryState } from "@/components/common/states";
import { api } from "@/lib/api/client";
import type { OwnMovement, Page, Submission } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-provider";
import { fmtDuration, fmtTime, humanize, isoDate } from "@/lib/format";
import { NoEmployeeLink } from "@/features/portal/no-link";
import { OWN_SUBMISSIONS_KEY, RequestCard, SubmitMovementForm } from "@/features/portal/own-requests";

function TodaySummary() {
  const today = isoDate();
  const query = useQuery({
    queryKey: ["me", "movements", today, today],
    queryFn: () => api<OwnMovement[]>("/auth/me/movements", { query: { start_date: today, end_date: today } }),
    refetchInterval: 60_000,
  });
  return (
    <Section
      title="Today"
      description="Recorded by the CCTV system"
      actions={
        <Link href="/employee-portal/movements" className="text-xs text-muted-foreground hover:text-foreground">
          View all
        </Link>
      }
    >
      <QueryState query={query} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No movements recorded today" />} rows={3}>
        {(items) => {
          const outside = items.filter((m) => m.session_type === "OUTSIDE");
          const outsideSec = outside.reduce((t, m) => t + (m.duration_seconds ?? 0), 0);
          const first = items.at(-1);
          return (
            <div>
              <dl className="grid grid-cols-3 divide-x border-b text-center">
                <div className="p-3">
                  <dt className="text-xs text-muted-foreground">First seen</dt>
                  <dd className="text-lg font-semibold tabular">{first ? fmtTime(first.started_at) : "—"}</dd>
                </div>
                <div className="p-3">
                  <dt className="text-xs text-muted-foreground">Times outside</dt>
                  <dd className="text-lg font-semibold tabular">{outside.length}</dd>
                </div>
                <div className="p-3">
                  <dt className="text-xs text-muted-foreground">Time outside</dt>
                  <dd className="text-lg font-semibold tabular">{fmtDuration(outsideSec)}</dd>
                </div>
              </dl>
              <ul className="divide-y text-sm">
                {items.slice(0, 5).map((m) => (
                  <li key={m.id} className="flex items-center justify-between px-4 py-2">
                    <span>
                      {humanize(m.session_type)}
                      {m.zone_name && <span className="text-muted-foreground"> · {m.zone_name}</span>}
                    </span>
                    <span className="text-xs text-muted-foreground tabular">
                      {fmtTime(m.started_at)} – {m.ended_at ? fmtTime(m.ended_at) : "now"}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          );
        }}
      </QueryState>
    </Section>
  );
}

function OpenRequests() {
  const query = useQuery({
    queryKey: [...OWN_SUBMISSIONS_KEY, "open"],
    queryFn: () => api<Page<Submission>>("/submissions", { query: { status: "PENDING", page_size: 10 } }),
  });
  return (
    <Section
      title="Pending requests"
      actions={
        <Link href="/employee-portal/history" className="text-xs text-muted-foreground hover:text-foreground">
          All requests
        </Link>
      }
    >
      <QueryState query={query} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No pending requests" />} rows={2}>
        {(page) => (
          <div className="divide-y">
            {page.items.map((s) => (
              <RequestCard key={s.id} s={s} />
            ))}
          </div>
        )}
      </QueryState>
    </Section>
  );
}

export default function PortalHome() {
  const { user } = useAuth();
  return (
    <>
      <PageHeader
        title={`Hello, ${user?.full_name.split(" ")[0] ?? ""}`}
        description="Let your team know before you step out, and check your own recorded movements."
      />
      {!user?.employee_id ? (
        <NoEmployeeLink />
      ) : (
        <>
          <Section title="Going outside?" description="Submit the reason, destination and expected return time">
            <SubmitMovementForm />
          </Section>
          <div className="grid gap-6 lg:grid-cols-2">
            <OpenRequests />
            <TodaySummary />
          </div>
        </>
      )}
    </>
  );
}
