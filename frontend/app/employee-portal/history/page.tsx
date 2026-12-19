"use client";

import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Pagination } from "@/components/common/data-table";
import { FilterBar, FilterItem, SimpleSelect, enumOptions } from "@/components/common/form-controls";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, QueryState } from "@/components/common/states";
import { api } from "@/lib/api/client";
import type { Page, Submission } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-provider";
import { NoEmployeeLink } from "@/features/portal/no-link";
import { OWN_SUBMISSIONS_KEY, RequestCard } from "@/features/portal/own-requests";

const STATUSES = ["PENDING", "APPROVED", "REJECTED", "CANCELLED"] as const;

export default function RequestHistoryPage() {
  const { user } = useAuth();
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: [...OWN_SUBMISSIONS_KEY, { status, page }],
    queryFn: () => api<Page<Submission>>("/submissions", { query: { status, page, page_size: 20 } }),
    placeholderData: keepPreviousData,
    enabled: !!user?.employee_id,
  });

  if (!user?.employee_id) return <NoEmployeeLink />;
  return (
    <>
      <PageHeader
        title="Request history"
        description="Your outside-movement requests, their review status and how they compare with recorded times."
      />
      <div className="rounded-md border bg-card">
        <FilterBar>
          <FilterItem label="Status">
            <SimpleSelect
              value={status}
              onChange={(v) => {
                setStatus(v);
                setPage(1);
              }}
              allLabel="All statuses"
              options={enumOptions(STATUSES)}
            />
          </FilterItem>
        </FilterBar>
        <QueryState query={query} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No requests yet" />}>
          {(data) => (
            <>
              <div className="divide-y">
                {data.items.map((s) => (
                  <RequestCard key={s.id} s={s} detailed />
                ))}
              </div>
              <Pagination page={data.page} pages={data.pages} total={data.total} onPage={setPage} />
            </>
          )}
        </QueryState>
      </div>
      <p className="text-xs text-muted-foreground">
        Differences between planned and recorded times are shown for information only and are reviewed by a person.
      </p>
    </>
  );
}
