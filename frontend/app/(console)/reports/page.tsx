"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { FileSpreadsheet, FileText, Loader2, Play } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { RankChart } from "@/components/common/charts";
import { EmployeePicker } from "@/components/common/employee-picker";
import { FilterBar, FilterItem, SimpleSelect } from "@/components/common/form-controls";
import { PageHeader, Section } from "@/components/common/page-header";
import { EmptyState, QueryState } from "@/components/common/states";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, downloadFile, errorMessage } from "@/lib/api/client";
import { useAllCameras, useDepartments, useZones } from "@/lib/api/queries";
import type { ReportJson } from "@/lib/api/types";
import { RequirePermission } from "@/lib/auth/auth-gate";
import { P } from "@/lib/auth/permissions";
import { fmtDateTime, humanize, isoDate } from "@/lib/format";

type Filter = "employee" | "department" | "zone" | "camera" | "unverified" | "pending";
const REPORTS: { key: string; path: string; label: string; description: string; filters: Filter[]; defaultPeriod: string }[] = [
  { key: "movement", path: "/reports/movement", label: "Employee movement", description: "Per-employee entries, exits and time outside", filters: ["employee", "department"], defaultPeriod: "daily" },
  { key: "entry-exit", path: "/reports/entry-exit", label: "Entry / exit history", description: "Every entry and exit detection", filters: ["employee", "department", "unverified"], defaultPeriod: "daily" },
  { key: "outside-duration", path: "/reports/outside-duration", label: "Outside duration", description: "Time outside per employee per day", filters: ["employee", "department"], defaultPeriod: "weekly" },
  { key: "zone-duration", path: "/reports/zone-duration", label: "Zone activity", description: "Time spent in each zone", filters: ["employee", "department", "zone"], defaultPeriod: "daily" },
  { key: "break-movement", path: "/reports/break-movement", label: "Break movement", description: "Break-area visits and durations", filters: ["employee", "department"], defaultPeriod: "daily" },
  { key: "camera-activity", path: "/reports/camera-activity", label: "Camera activity", description: "Detections and uptime per camera", filters: [], defaultPeriod: "daily" },
  { key: "unknown-detections", path: "/reports/unknown-detections", label: "Unknown detections", description: "Unidentified people seen by cameras", filters: ["camera", "pending"], defaultPeriod: "weekly" },
];

const LABEL_KEYS = ["full_name", "zone", "camera", "employee_code", "date"];

function fmtCell(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "string" && /^\d{4}-\d{2}-\d{2}T/.test(v)) return fmtDateTime(v);
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toFixed(1);
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

/** Preferred measures to chart; event-list reports fall back to counting records. */
const VALUE_KEYS = ["outside_minutes", "total_minutes", "minutes", "total_events"];

/** Sums a measure (or counts records) per employee/zone/camera; top 12. */
function chartFor(r: ReportJson) {
  if (!r.rows.length) return null;
  const labelKey = LABEL_KEYS.find((k) => r.columns.some((c) => c.key === k));
  if (!labelKey) return null;
  const value = r.columns.find((c) => VALUE_KEYS.includes(c.key));
  const totals = new Map<string, number>();
  r.rows.forEach((row) => {
    const label = String(row[labelKey] ?? "Unidentified");
    const v = value ? Number(row[value.key] ?? 0) : 1;
    totals.set(label, (totals.get(label) ?? 0) + v);
  });
  const data = [...totals.entries()]
    .map(([label, v]) => ({ label, value: Math.round(v * 10) / 10 }))
    .sort((a, b) => b.value - a.value)
    .slice(0, 12);
  const measure = value?.label ?? "Records";
  return { data, measure, title: `${measure} by ${r.columns.find((c) => c.key === labelKey)?.label.toLowerCase() ?? labelKey}` };
}

function ReportsView() {
  const departments = useDepartments();
  const zones = useZones(true);
  const cameras = useAllCameras();
  const [reportKey, setReportKey] = useState(REPORTS[0].key);
  const report = REPORTS.find((r) => r.key === reportKey)!;
  const [period, setPeriod] = useState(report.defaultPeriod);
  const [date, setDate] = useState(isoDate());
  const [start, setStart] = useState(isoDate());
  const [end, setEnd] = useState(isoDate());
  const [employee, setEmployee] = useState("");
  const [department, setDepartment] = useState("");
  const [zone, setZone] = useState("");
  const [camera, setCamera] = useState("");
  const [unverified, setUnverified] = useState(false);
  const [pending, setPending] = useState(true);
  const [submitted, setSubmitted] = useState<typeof params | null>(null);
  const [exporting, setExporting] = useState<string | null>(null);

  const params = useMemo(() => {
    const has = (f: Filter) => report.filters.includes(f);
    return {
      period,
      ...(period === "custom" ? { start_date: start, end_date: end } : { date }),
      employee_id: has("employee") ? employee : undefined,
      department_id: has("department") ? department : undefined,
      zone_id: has("zone") ? zone : undefined,
      camera_id: has("camera") ? camera : undefined,
      include_unverified: has("unverified") ? unverified : undefined,
      include_pending: has("pending") ? pending : undefined,
    };
  }, [report, period, start, end, date, employee, department, zone, camera, unverified, pending]);

  const query = useQuery({
    queryKey: ["reports", report.path, submitted],
    queryFn: () => api<ReportJson>(report.path, { query: { ...submitted, format: "json" } }),
    enabled: submitted !== null,
    staleTime: Infinity,
  });
  const chart = query.data ? chartFor(query.data) : null;

  const exportAs = async (format: "pdf" | "xlsx") => {
    setExporting(format);
    try {
      await downloadFile(report.path, { ...params, format }, `${report.key}.${format}`);
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setExporting(null);
    }
  };

  return (
    <>
      <PageHeader
        title="Reports"
        description="Generated by the backend from verified and auto-accepted records. Exports match the on-screen data."
        actions={
          <>
            <Button variant="outline" onClick={() => exportAs("pdf")} disabled={!!exporting}>
              {exporting === "pdf" ? <Loader2 className="animate-spin" /> : <FileText />} PDF
            </Button>
            <Button variant="outline" onClick={() => exportAs("xlsx")} disabled={!!exporting}>
              {exporting === "xlsx" ? <Loader2 className="animate-spin" /> : <FileSpreadsheet />} Excel
            </Button>
          </>
        }
      />
      <div className="rounded-md border bg-card">
        <FilterBar>
          <FilterItem label="Report" className="min-w-52">
            <SimpleSelect
              value={reportKey}
              onChange={(v) => {
                setReportKey(v);
                setPeriod(REPORTS.find((r) => r.key === v)!.defaultPeriod);
                setSubmitted(null);
              }}
              options={REPORTS.map((r) => ({ value: r.key, label: r.label }))}
            />
          </FilterItem>
          <FilterItem label="Period">
            <SimpleSelect
              value={period}
              onChange={setPeriod}
              options={["daily", "weekly", "monthly", "custom"].map((p) => ({ value: p, label: humanize(p) }))}
            />
          </FilterItem>
          {period === "custom" ? (
            <>
              <FilterItem label="From">
                <Input type="date" value={start} max={end} onChange={(e) => setStart(e.target.value)} />
              </FilterItem>
              <FilterItem label="To">
                <Input type="date" value={end} min={start} onChange={(e) => setEnd(e.target.value)} />
              </FilterItem>
            </>
          ) : (
            <FilterItem label={period === "daily" ? "Day" : `Any day in the ${period === "weekly" ? "week" : "month"}`}>
              <Input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
            </FilterItem>
          )}
          {report.filters.includes("employee") && (
            <FilterItem label="Employee">
              <EmployeePicker value={employee} onChange={setEmployee} />
            </FilterItem>
          )}
          {report.filters.includes("department") && (
            <FilterItem label="Department">
              <SimpleSelect
                value={department}
                onChange={setDepartment}
                allLabel="All departments"
                options={(departments.data ?? []).map((d) => ({ value: d.id, label: d.name }))}
              />
            </FilterItem>
          )}
          {report.filters.includes("zone") && (
            <FilterItem label="Zone">
              <SimpleSelect value={zone} onChange={setZone} allLabel="All zones" options={(zones.data ?? []).map((z) => ({ value: z.id, label: z.name }))} />
            </FilterItem>
          )}
          {report.filters.includes("camera") && (
            <FilterItem label="Camera">
              <SimpleSelect
                value={camera}
                onChange={setCamera}
                allLabel="All cameras"
                options={(cameras.data ?? []).map((c) => ({ value: c.id, label: c.name }))}
              />
            </FilterItem>
          )}
          {report.filters.includes("unverified") && (
            <label className="flex items-center gap-2 pb-2 text-xs text-muted-foreground">
              <Checkbox checked={unverified} onCheckedChange={(v) => setUnverified(v === true)} /> Include unverified
            </label>
          )}
          {report.filters.includes("pending") && (
            <label className="flex items-center gap-2 pb-2 text-xs text-muted-foreground">
              <Checkbox checked={pending} onCheckedChange={(v) => setPending(v === true)} /> Include pending review
            </label>
          )}
          <Button className="ml-auto" onClick={() => setSubmitted({ ...params })}>
            <Play /> Generate
          </Button>
        </FilterBar>
        <p className="px-4 py-2 text-xs text-muted-foreground">{report.description}</p>
      </div>

      {submitted === null ? (
        <div className="rounded-md border bg-card">
          <EmptyState title="Choose a report and press Generate" description="Daily, weekly, monthly or custom ranges; filter by employee where supported." />
        </div>
      ) : (
        <QueryState query={query}>
          {(r) => (
            <div className="space-y-4">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="text-base font-semibold">
                  {r.title} <span className="font-normal text-muted-foreground">· {r.period}</span>
                </h2>
                <p className="text-xs text-muted-foreground">Generated {fmtDateTime(r.generated_at)}</p>
              </div>
              {Object.keys(r.summary).length > 0 && (
                <div className="flex flex-wrap gap-3">
                  {Object.entries(r.summary).map(([k, v]) => (
                    <div key={k} className="rounded-md border bg-card px-3 py-2">
                      <p className="text-xs text-muted-foreground">{humanize(k)}</p>
                      <p className="text-lg font-semibold tabular">{fmtCell(v)}</p>
                    </div>
                  ))}
                </div>
              )}
              {chart && (
                <Section title={chart.title} description="Top 12">
                  <div className="p-4">
                    <RankChart data={chart.data} labelKey="label" valueKey="value" valueLabel={chart.measure} />
                  </div>
                </Section>
              )}
              <Section title="Data">
                {r.rows.length === 0 ? (
                  <EmptyState title="No records for this period" />
                ) : (
                  <Table>
                    <TableHeader>
                      <TableRow className="hover:bg-transparent">
                        {r.columns.map((c) => (
                          <TableHead key={c.key} className="h-9 text-xs">
                            {c.label}
                          </TableHead>
                        ))}
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {r.rows.map((row, i) => (
                        <TableRow key={i}>
                          {r.columns.map((c) => (
                            <TableCell key={c.key} className="py-1.5 text-sm tabular">
                              {fmtCell(row[c.key])}
                            </TableCell>
                          ))}
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                )}
              </Section>
              {r.notes.length > 0 && (
                <ul className="list-disc space-y-1 pl-5 text-xs text-muted-foreground">
                  {r.notes.map((n) => (
                    <li key={n}>{n}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </QueryState>
      )}
    </>
  );
}

export default function ReportsPage() {
  return (
    <RequirePermission perms={[P.REPORTS_READ]}>
      <ReportsView />
    </RequirePermission>
  );
}
