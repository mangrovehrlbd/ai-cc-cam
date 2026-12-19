"use client";

import Link from "next/link";
import { useDeferredValue, useState } from "react";
import { useRouter } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Plus, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { DataTable, Pagination, type Column } from "@/components/common/data-table";
import { FilterBar, FilterItem, SimpleSelect, enumOptions } from "@/components/common/form-controls";
import { PageHeader } from "@/components/common/page-header";
import { StatusBadge } from "@/components/common/status-badge";
import { RequirePermission } from "@/lib/auth/auth-gate";
import { api } from "@/lib/api/client";
import { useDepartments } from "@/lib/api/queries";
import type { Employee, Page } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { fmtRelative } from "@/lib/format";

const columns: Column<Employee>[] = [
  {
    key: "name",
    header: "Employee",
    cell: (e) => (
      <div className="min-w-0">
        <p className="truncate font-medium">{e.full_name}</p>
        <p className="text-xs text-muted-foreground">{e.employee_code}</p>
      </div>
    ),
  },
  { key: "dept", header: "Department", cell: (e) => e.department?.name ?? "—", hideOnMobile: true },
  { key: "designation", header: "Designation", cell: (e) => e.designation ?? "—", hideOnMobile: true },
  { key: "status", header: "Status", cell: (e) => <StatusBadge value={e.status} /> },
  {
    key: "presence",
    header: "Presence",
    cell: (e) => (
      <div className="flex flex-col gap-0.5">
        <StatusBadge value={e.presence_status} />
        <span className="text-xs text-muted-foreground">{e.last_seen_at ? fmtRelative(e.last_seen_at) : "Not seen"}</span>
      </div>
    ),
    hideOnMobile: true,
  },
];

function EmployeesList() {
  const router = useRouter();
  const { can } = useAuth();
  const departments = useDepartments();
  const [q, setQ] = useState("");
  const [department, setDepartment] = useState("");
  const [status, setStatus] = useState("ACTIVE");
  const [presence, setPresence] = useState("");
  const [page, setPage] = useState(1);
  const search = useDeferredValue(q);

  const query = useQuery({
    queryKey: ["employees", "list", { search, department, status, presence, page }],
    queryFn: () =>
      api<Page<Employee>>("/employees", {
        query: { q: search, department_id: department, status, presence_status: presence, page, page_size: 25 },
      }),
    placeholderData: keepPreviousData,
  });
  const reset = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setPage(1);
  };

  return (
    <>
      <PageHeader
        title="Employees"
        description="Registered workforce. Counts and lists always come from the backend."
        actions={
          can(P.EMPLOYEES_WRITE) && (
            <Button asChild>
              <Link href="/employees/create">
                <Plus /> Add employee
              </Link>
            </Button>
          )
        }
      />
      <div className="rounded-md border bg-card">
        <FilterBar>
          <FilterItem label="Search" className="min-w-56 flex-1">
            <div className="relative">
              <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input className="pl-8" placeholder="Name, ID or email" value={q} onChange={(e) => reset(setQ)(e.target.value)} />
            </div>
          </FilterItem>
          <FilterItem label="Department">
            <SimpleSelect
              value={department}
              onChange={reset(setDepartment)}
              allLabel="All departments"
              options={(departments.data ?? []).map((d) => ({ value: d.id, label: d.name }))}
            />
          </FilterItem>
          <FilterItem label="Status">
            <SimpleSelect value={status} onChange={reset(setStatus)} allLabel="Any status" options={enumOptions(["ACTIVE", "INACTIVE"])} />
          </FilterItem>
          <FilterItem label="Presence">
            <SimpleSelect
              value={presence}
              onChange={reset(setPresence)}
              allLabel="Any presence"
              options={enumOptions(["INSIDE", "OUTSIDE", "UNKNOWN"])}
            />
          </FilterItem>
        </FilterBar>
        <DataTable
          columns={columns}
          rows={query.data?.items}
          rowKey={(e) => e.id}
          isPending={query.isPending}
          error={query.error}
          onRetry={() => query.refetch()}
          onRowClick={(e) => router.push(`/employees/${e.id}`)}
        />
        {query.data && <Pagination page={query.data.page} pages={query.data.pages} total={query.data.total} onPage={setPage} />}
      </div>
    </>
  );
}

export default function EmployeesPage() {
  return (
    <RequirePermission perms={[P.EMPLOYEES_READ]}>
      <EmployeesList />
    </RequirePermission>
  );
}
