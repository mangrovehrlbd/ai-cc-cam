"use client";

import Link from "next/link";
import { useLayoutEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { DataTable, Pagination, type Column } from "@/components/common/data-table";
import { EmployeePicker } from "@/components/common/employee-picker";
import { isTestEvent } from "@/components/common/event-row";
import { Field, FilterBar, FilterItem, SimpleSelect, enumOptions } from "@/components/common/form-controls";
import { PageHeader } from "@/components/common/page-header";
import { Confidence, StatusBadge } from "@/components/common/status-badge";
import { EventReviewSheet } from "@/features/movements/event-review";
import { api } from "@/lib/api/client";
import { useAllCameras, useZones } from "@/lib/api/queries";
import type { DetectionEvent, MovementSession, Page } from "@/lib/api/types";
import { RequirePermission } from "@/lib/auth/auth-gate";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import {
  EVENT_TYPES,
  REVIEW_STATUSES,
  addDays,
  dayStartIso,
  fmtDateTime,
  fmtDuration,
  fromLocalInput,
  humanize,
  isoDate,
  toLocalInput,
} from "@/lib/format";
import { useAction } from "@/lib/hooks";

/** Date range filter shared by both tabs (inclusive local days). */
function useRange(days = 7) {
  const [from, setFrom] = useState(isoDate(addDays(new Date(), -(days - 1))));
  const [to, setTo] = useState(isoDate());
  const query = { start: from ? dayStartIso(from) : undefined, end: to ? dayStartIso(isoDate(addDays(new Date(`${to}T00:00:00`), 1))) : undefined };
  return { from, to, setFrom, setTo, query };
}

function RangeFilter({ range, onChange }: { range: ReturnType<typeof useRange>; onChange: () => void }) {
  return (
    <>
      <FilterItem label="From">
        <Input type="date" value={range.from} max={range.to} onChange={(e) => (range.setFrom(e.target.value), onChange())} />
      </FilterItem>
      <FilterItem label="To">
        <Input type="date" value={range.to} min={range.from} onChange={(e) => (range.setTo(e.target.value), onChange())} />
      </FilterItem>
    </>
  );
}

function EventsTab() {
  const params = useSearchParams();
  const cameras = useAllCameras();
  const zones = useZones(true);
  const range = useRange();
  const [employee, setEmployee] = useState("");
  const [camera, setCamera] = useState("");
  const [zone, setZone] = useState("");
  const [type, setType] = useState("");
  const [review, setReview] = useState(params.get("review_status") ?? "");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<DetectionEvent | null>(null);
  useLayoutEffect(() => () => setSelected(null), []);
  const resetPage = () => setPage(1);

  const query = useQuery({
    queryKey: ["events", "list", { ...range.query, employee, camera, zone, type, review, page }],
    queryFn: () =>
      api<Page<DetectionEvent>>("/events", {
        query: {
          ...range.query,
          employee_id: employee,
          camera_id: camera,
          zone_id: zone,
          event_type: type,
          review_status: review,
          page,
          page_size: 50,
        },
      }),
    placeholderData: keepPreviousData,
  });

  const columns: Column<DetectionEvent>[] = [
    {
      key: "employee",
      header: "Employee",
      cell: (e) =>
        e.employee ? (
          <div>
            <p className="font-medium">{e.employee.full_name}</p>
            <p className="text-xs text-muted-foreground">{e.employee.employee_code}</p>
          </div>
        ) : (
          <span className="text-muted-foreground">Unidentified</span>
        ),
    },
    {
      key: "type",
      header: "Event",
      cell: (e) => (
        <span>
          {humanize(e.event_type)}
          {isTestEvent(e) && <span className="ml-2 rounded-sm border px-1 text-[10px] uppercase text-muted-foreground">Test</span>}
        </span>
      ),
    },
    { key: "camera", header: "Camera", cell: (e) => e.camera.name, hideOnMobile: true },
    { key: "zone", header: "Zone", cell: (e) => e.zone?.name ?? "—", hideOnMobile: true },
    { key: "time", header: "Time", cell: (e) => <span className="tabular">{fmtDateTime(e.occurred_at)}</span> },
    { key: "conf", header: "Confidence", cell: (e) => <Confidence value={e.identity_confidence ?? e.confidence} />, hideOnMobile: true },
    { key: "review", header: "Review", cell: (e) => <StatusBadge value={e.review_status} /> },
  ];

  return (
    <div className="rounded-md border bg-card">
      <FilterBar>
        <RangeFilter range={range} onChange={resetPage} />
        <FilterItem label="Employee">
          <EmployeePicker value={employee} onChange={(v) => (setEmployee(v), resetPage())} />
        </FilterItem>
        <FilterItem label="Camera">
          <SimpleSelect
            value={camera}
            onChange={(v) => (setCamera(v), resetPage())}
            allLabel="All cameras"
            options={(cameras.data ?? []).map((c) => ({ value: c.id, label: c.name }))}
          />
        </FilterItem>
        <FilterItem label="Zone">
          <SimpleSelect
            value={zone}
            onChange={(v) => (setZone(v), resetPage())}
            allLabel="All zones"
            options={(zones.data ?? []).map((z) => ({ value: z.id, label: z.name }))}
          />
        </FilterItem>
        <FilterItem label="Event type">
          <SimpleSelect value={type} onChange={(v) => (setType(v), resetPage())} allLabel="All events" options={enumOptions(EVENT_TYPES)} />
        </FilterItem>
        <FilterItem label="Review status">
          <SimpleSelect value={review} onChange={(v) => (setReview(v), resetPage())} allLabel="Any" options={enumOptions(REVIEW_STATUSES)} />
        </FilterItem>
      </FilterBar>
      <DataTable
        columns={columns}
        rows={query.data?.items}
        rowKey={(e) => e.id}
        isPending={query.isPending}
        error={query.error}
        onRetry={() => query.refetch()}
        onRowClick={setSelected}
      />
      {query.data && <Pagination page={query.data.page} pages={query.data.pages} total={query.data.total} onPage={setPage} />}
      <EventReviewSheet event={selected} onClose={() => setSelected(null)} />
    </div>
  );
}

function CorrectSessionDialog({ session, onClose }: { session: MovementSession | null; onClose: () => void }) {
  const [start, setStart] = useState(toLocalInput(session?.started_at));
  const [end, setEnd] = useState(toLocalInput(session?.ended_at));
  const [voidIt, setVoidIt] = useState(false);
  const [reason, setReason] = useState("");
  const save = useAction(
    () =>
      api(`/movements/sessions/${session!.id}/correct`, {
        method: "POST",
        body: {
          started_at: start ? fromLocalInput(start) : null,
          ended_at: end ? fromLocalInput(end) : null,
          void: voidIt,
          reason,
        },
      }),
    { success: "Session corrected; the original AI record is kept", invalidate: [["sessions"], ["dashboard"]], onSuccess: onClose },
  );
  return (
    <Dialog open={!!session} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Correct movement session</DialogTitle>
          <DialogDescription>
            {session?.employee.full_name} · {humanize(session?.session_type)}. Corrections are audited and the AI events stay unchanged.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Started">{(id) => <Input id={id} type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} disabled={voidIt} />}</Field>
          <Field label="Ended">{(id) => <Input id={id} type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} disabled={voidIt} />}</Field>
          <label className="flex items-center gap-2 text-sm sm:col-span-2">
            <Checkbox checked={voidIt} onCheckedChange={(v) => setVoidIt(v === true)} /> Void this session (it was not a real movement)
          </label>
          <Field label="Reason" required className="sm:col-span-2" hint="At least 3 characters">
            {(id, d) => <Textarea id={id} aria-describedby={d} rows={2} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000} />}
          </Field>
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={reason.trim().length < 3 || save.isPending} onClick={() => save.mutate(undefined)}>
            Save correction
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function SessionsTab() {
  const { can } = useAuth();
  const zones = useZones(true);
  const range = useRange();
  const [employee, setEmployee] = useState("");
  const [type, setType] = useState("OUTSIDE");
  const [status, setStatus] = useState("");
  const [zone, setZone] = useState("");
  const [flagged, setFlagged] = useState(false);
  const [page, setPage] = useState(1);
  const [correcting, setCorrecting] = useState<MovementSession | null>(null);
  useLayoutEffect(() => () => setCorrecting(null), []);
  const resetPage = () => setPage(1);

  const query = useQuery({
    queryKey: ["sessions", "list", { ...range.query, employee, type, status, zone, flagged, page }],
    queryFn: () =>
      api<Page<MovementSession>>("/movements/sessions", {
        query: {
          ...range.query,
          employee_id: employee,
          session_type: type,
          status,
          zone_id: zone,
          flagged_only: flagged || undefined,
          page,
          page_size: 50,
        },
      }),
    placeholderData: keepPreviousData,
  });

  const pageTotal = useMemo(
    () => (query.data?.items ?? []).filter((s) => s.status !== "VOID").reduce((sum, s) => sum + (s.duration_seconds ?? 0), 0),
    [query.data],
  );

  const columns: Column<MovementSession>[] = [
    {
      key: "employee",
      header: "Employee",
      cell: (s) => (
        <Link href={`/employees/${s.employee_id}`} className="hover:underline" onClick={(e) => e.stopPropagation()}>
          <p className="font-medium">{s.employee.full_name}</p>
          <p className="text-xs text-muted-foreground">{s.employee.employee_code}</p>
        </Link>
      ),
    },
    { key: "type", header: "Type", cell: (s) => (s.session_type === "OUTSIDE" ? "Outside" : (s.zone?.name ?? "Zone")) },
    { key: "start", header: "Left / entered", cell: (s) => <span className="tabular">{fmtDateTime(s.started_at)}</span> },
    { key: "end", header: "Returned / exited", cell: (s) => <span className="tabular">{fmtDateTime(s.ended_at)}</span>, hideOnMobile: true },
    { key: "duration", header: "Duration", cell: (s) => <span className="tabular">{fmtDuration(s.duration_seconds)}</span> },
    {
      key: "status",
      header: "Status",
      cell: (s) => (
        <div className="flex flex-wrap gap-1">
          <StatusBadge value={s.status} />
          {s.source === "MANUAL" && <StatusBadge value="NOT_REQUIRED" label="Manual" />}
          {s.is_corrected && <StatusBadge value="NOT_REQUIRED" label="Corrected" />}
          {s.flags.map((f) => (
            <StatusBadge key={f} value="INCOMPLETE" label={humanize(f)} />
          ))}
        </div>
      ),
    },
  ];
  if (can(P.MOVEMENTS_CORRECT)) {
    columns.push({
      key: "actions",
      header: <span className="sr-only">Actions</span>,
      className: "text-right",
      cell: (s) => (
        <Button variant="ghost" size="sm" onClick={() => setCorrecting(s)} disabled={s.status === "VOID"}>
          Correct
        </Button>
      ),
    });
  }

  return (
    <div className="rounded-md border bg-card">
      <FilterBar>
        <RangeFilter range={range} onChange={resetPage} />
        <FilterItem label="Employee">
          <EmployeePicker value={employee} onChange={(v) => (setEmployee(v), resetPage())} />
        </FilterItem>
        <FilterItem label="Type">
          <SimpleSelect
            value={type}
            onChange={(v) => (setType(v), resetPage())}
            allLabel="All sessions"
            options={[
              { value: "OUTSIDE", label: "Outside premises" },
              { value: "ZONE", label: "Indoor zones" },
            ]}
          />
        </FilterItem>
        <FilterItem label="Zone">
          <SimpleSelect
            value={zone}
            onChange={(v) => (setZone(v), resetPage())}
            allLabel="All zones"
            options={(zones.data ?? []).map((z) => ({ value: z.id, label: z.name }))}
          />
        </FilterItem>
        <FilterItem label="Status">
          <SimpleSelect
            value={status}
            onChange={(v) => (setStatus(v), resetPage())}
            allLabel="Any"
            options={enumOptions(["OPEN", "CLOSED", "INCOMPLETE", "OVERNIGHT", "VOID"])}
          />
        </FilterItem>
        <label className="flex items-center gap-2 pb-2 text-xs text-muted-foreground">
          <Checkbox checked={flagged} onCheckedChange={(v) => (setFlagged(v === true), resetPage())} /> Flagged only
        </label>
      </FilterBar>
      {query.data && query.data.items.length > 0 && (
        <p className="border-b px-4 py-2 text-xs text-muted-foreground">
          Total duration on this page: <span className="font-medium text-foreground">{fmtDuration(pageTotal)}</span>. Incomplete records
          (missing exit or entry) are flagged, never guessed.
        </p>
      )}
      <DataTable columns={columns} rows={query.data?.items} rowKey={(s) => s.id} isPending={query.isPending} error={query.error} onRetry={() => query.refetch()} />
      {query.data && <Pagination page={query.data.page} pages={query.data.pages} total={query.data.total} onPage={setPage} />}
      {correcting && <CorrectSessionDialog key={correcting.id} session={correcting} onClose={() => setCorrecting(null)} />}
    </div>
  );
}

function MovementLogs() {
  const { can } = useAuth();
  const params = useSearchParams();
  return (
    <>
      <PageHeader
        title="Movement logs"
        description="AI detections and the movement sessions derived from them. Low-confidence identities stay unassigned until reviewed."
      />
      <Tabs defaultValue={params.get("tab") === "sessions" ? "sessions" : "events"}>
        <TabsList>
          <TabsTrigger value="events">Detection events</TabsTrigger>
          {can(P.MOVEMENTS_READ) && <TabsTrigger value="sessions">Movement sessions</TabsTrigger>}
        </TabsList>
        <TabsContent value="events">
          <EventsTab />
        </TabsContent>
        <TabsContent value="sessions">
          <SessionsTab />
        </TabsContent>
      </Tabs>
    </>
  );
}

export default function MovementLogsPage() {
  return (
    <RequirePermission perms={[P.EVENTS_READ]}>
      <MovementLogs />
    </RequirePermission>
  );
}
