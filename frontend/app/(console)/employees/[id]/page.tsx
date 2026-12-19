"use client";

import Link from "next/link";
import { useLayoutEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { ArrowLeft, ImagePlus, Pencil, Trash2, UserRound } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { Section } from "@/components/common/page-header";
import { ErrorState, LoadingRows } from "@/components/common/states";
import { StatusBadge } from "@/components/common/status-badge";
import { EmployeeForm } from "@/features/employees/employee-form";
import { FaceProfiles } from "@/features/employees/face-profiles";
import { EmployeeTimeline } from "@/features/employees/timeline";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, errorMessage } from "@/lib/api/client";
import { useEmployee, useZones } from "@/lib/api/queries";
import type { Employee, EmployeeUpdate } from "@/lib/api/types";
import { RequirePermission } from "@/lib/auth/auth-gate";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { fmtDate, fmtRelative } from "@/lib/format";
import { nullifyEmpty, useAction, useAuthedImage } from "@/lib/hooks";

function Photo({ employee }: { employee: Employee }) {
  const { can } = useAuth();
  const [version, setVersion] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const url = useAuthedImage(employee.has_profile_photo ? `/employees/${employee.id}/photo` : null, version);
  const invalidate = [["employees", employee.id], ["employees", "list"]];
  const upload = useAction(
    (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return api(`/employees/${employee.id}/photo`, { method: "PUT", form });
    },
    { success: "Photo updated", invalidate, onSuccess: () => setVersion((v) => v + 1) },
  );
  const remove = useAction(() => api(`/employees/${employee.id}/photo`, { method: "DELETE" }), {
    success: "Photo removed",
    invalidate,
  });

  return (
    <div className="flex flex-col items-center gap-2">
      <div className="flex size-24 items-center justify-center overflow-hidden rounded-md border bg-muted">
        {/* eslint-disable-next-line @next/next/no-img-element -- authenticated blob URL */}
        {url ? <img src={url} alt={`${employee.full_name}`} className="size-full object-cover" /> : <UserRound className="size-8 text-muted-foreground" />}
      </div>
      {can(P.EMPLOYEES_WRITE) && (
        <div className="flex gap-1">
          <input
            ref={input}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) upload.mutate(f);
              e.target.value = "";
            }}
          />
          <Button variant="outline" size="icon-sm" onClick={() => input.current?.click()} aria-label="Upload photo" disabled={upload.isPending}>
            <ImagePlus />
          </Button>
          {employee.has_profile_photo && (
            <ConfirmDialog
              trigger={
                <Button variant="outline" size="icon-sm" aria-label="Remove photo">
                  <Trash2 />
                </Button>
              }
              title="Remove profile photo?"
              description="The photo is deleted permanently."
              confirmLabel="Remove"
              destructive
              onConfirm={() => remove.mutate(undefined)}
            />
          )}
        </div>
      )}
    </div>
  );
}

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 text-sm break-words">{children || "—"}</dd>
    </div>
  );
}

function EmployeeProfile({ id }: { id: string }) {
  const { can } = useAuth();
  const query = useEmployee(id);
  const zones = useZones(true);
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  useLayoutEffect(() => () => setEditing(false), []);
  const invalidate = [["employees"]];
  const toggle = useAction((activate: boolean) => api(`/employees/${id}/${activate ? "activate" : "deactivate"}`, { method: "POST" }), {
    success: "Status updated",
    invalidate,
  });

  if (query.isPending) return <LoadingRows rows={6} />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  const e = query.data;
  const zoneName = (zid: string | null) => zones.data?.find((z) => z.id === zid)?.name;

  return (
    <>
      <Button variant="ghost" size="sm" asChild className="-ml-2 w-fit">
        <Link href="/employees">
          <ArrowLeft /> Employees
        </Link>
      </Button>
      <div className="flex flex-col gap-4 rounded-md border bg-card p-4 sm:flex-row sm:items-start">
        <Photo employee={e} />
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold">{e.full_name}</h1>
            <StatusBadge value={e.status} />
            <StatusBadge value={e.presence_status} />
          </div>
          <p className="text-sm text-muted-foreground">
            {e.employee_code} · {e.designation ?? "No designation"} · {e.department?.name ?? "No department"}
          </p>
          <p className="text-xs text-muted-foreground">
            Last seen {fmtRelative(e.last_seen_at)}
            {e.current_zone_id && zoneName(e.current_zone_id) ? ` in ${zoneName(e.current_zone_id)}` : ""}
          </p>
        </div>
        {can(P.EMPLOYEES_WRITE) && (
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
              <Pencil /> Edit
            </Button>
            <ConfirmDialog
              trigger={<Button variant={e.status === "ACTIVE" ? "destructive" : "outline"} size="sm">{e.status === "ACTIVE" ? "Deactivate" : "Activate"}</Button>}
              title={e.status === "ACTIVE" ? "Deactivate employee?" : "Activate employee?"}
              description={
                e.status === "ACTIVE"
                  ? "The employee is removed from live counts and face recognition. History is kept."
                  : "The employee is included in monitoring again."
              }
              confirmLabel={e.status === "ACTIVE" ? "Deactivate" : "Activate"}
              destructive={e.status === "ACTIVE"}
              onConfirm={() => toggle.mutate(e.status !== "ACTIVE")}
            />
          </div>
        )}
      </div>

      <Tabs defaultValue="overview">
        <TabsList>
          <TabsTrigger value="overview">Overview</TabsTrigger>
          {can(P.MOVEMENTS_READ) && <TabsTrigger value="movement">Movement history</TabsTrigger>}
          {can(P.BIOMETRICS_READ) && <TabsTrigger value="face">Face enrolment</TabsTrigger>}
        </TabsList>
        <TabsContent value="overview">
          <Section title="Details">
            <dl className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-3">
              <Detail label="Email">{e.email}</Detail>
              <Detail label="Phone">{e.phone}</Detail>
              <Detail label="Joined on">{e.joined_on ? fmtDate(e.joined_on) : null}</Detail>
              <Detail label="Designated zone">{zoneName(e.designated_zone_id)}</Detail>
              <Detail label="Presence updated">{e.presence_updated_at ? fmtRelative(e.presence_updated_at) : null}</Detail>
              <Detail label="Record created">{fmtDate(e.created_at)}</Detail>
              <Detail label="Address">{e.address}</Detail>
            </dl>
          </Section>
        </TabsContent>
        <TabsContent value="movement">
          <Section title="Movement history" description="Detections and movement sessions; unverified detections are marked">
            <EmployeeTimeline employeeId={e.id} />
          </Section>
        </TabsContent>
        <TabsContent value="face">
          <Section title="Face enrolment" description="Consent-based; templates are stored encrypted on the AI engine only">
            <FaceProfiles employeeId={e.id} active={e.status === "ACTIVE"} />
          </Section>
        </TabsContent>
      </Tabs>

      <Dialog open={editing} onOpenChange={setEditing}>
        <DialogContent className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>Edit employee</DialogTitle>
            <DialogDescription>Changes are recorded in the audit log.</DialogDescription>
          </DialogHeader>
          <EmployeeForm
            initial={e}
            lockCode
            submitLabel="Save changes"
            onCancel={() => setEditing(false)}
            onSubmit={async (values) => {
              // eslint-disable-next-line @typescript-eslint/no-unused-vars
              const { employee_code, ...rest } = nullifyEmpty(values);
              try {
                await api<Employee>(`/employees/${e.id}`, { method: "PATCH", body: rest as EmployeeUpdate });
                qc.invalidateQueries({ queryKey: ["employees"] });
                toast.success("Employee updated");
                setEditing(false);
              } catch (err) {
                toast.error(errorMessage(err));
                throw err;
              }
            }}
          />
        </DialogContent>
      </Dialog>
    </>
  );
}

export default function EmployeePage() {
  const { id } = useParams<{ id: string }>();
  return (
    <RequirePermission perms={[P.EMPLOYEES_READ]}>
      <EmployeeProfile id={id} />
    </RequirePermission>
  );
}
