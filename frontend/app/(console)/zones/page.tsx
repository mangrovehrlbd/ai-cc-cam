"use client";

import { useLayoutEffect, useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { DataTable, type Column } from "@/components/common/data-table";
import { Field, SimpleSelect, enumOptions } from "@/components/common/form-controls";
import { PageHeader } from "@/components/common/page-header";
import { StatusBadge } from "@/components/common/status-badge";
import { api } from "@/lib/api/client";
import { useZones } from "@/lib/api/queries";
import type { Zone } from "@/lib/api/types";
import { RequirePermission } from "@/lib/auth/auth-gate";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { ZONE_TYPES, humanize } from "@/lib/format";
import { useAction } from "@/lib/hooks";

const schema = z.object({
  name: z.string().trim().min(1, "Name is required").max(120),
  zone_type: z.enum(ZONE_TYPES),
  description: z.string().max(1000),
  max_dwell_minutes: z
    .string()
    .refine((v) => v === "" || (/^\d+$/.test(v) && +v >= 1 && +v <= 1440), "Whole minutes between 1 and 1440"),
  is_restricted: z.boolean(),
});
type Values = z.infer<typeof schema>;

function ZoneDialog({ zone, open, onOpenChange }: { zone: Zone | null; open: boolean; onOpenChange: (o: boolean) => void }) {
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    values: {
      name: zone?.name ?? "",
      zone_type: (zone?.zone_type ?? "CUSTOM") as Values["zone_type"],
      description: zone?.description ?? "",
      max_dwell_minutes: zone?.max_dwell_minutes ? String(zone.max_dwell_minutes) : "",
      is_restricted: zone?.is_restricted ?? false,
    },
  });
  const save = useAction(
    (v: Values) => {
      const body = {
        ...v,
        description: v.description || null,
        max_dwell_minutes: v.max_dwell_minutes ? Number(v.max_dwell_minutes) : null,
      };
      return zone ? api(`/zones/${zone.id}`, { method: "PATCH", body }) : api("/zones", { method: "POST", body });
    },
    { success: zone ? "Zone updated" : "Zone created", invalidate: [["zones"]], onSuccess: () => onOpenChange(false) },
  );
  const { errors } = form.formState;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{zone ? "Edit zone" : "Add zone"}</DialogTitle>
          <DialogDescription>Zones are areas cameras report into, such as the main gate or break area.</DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={form.handleSubmit((v) => save.mutate(v))} noValidate>
          <Field label="Name" required error={errors.name?.message}>
            {(id) => <Input id={id} aria-invalid={!!errors.name} {...form.register("name")} />}
          </Field>
          <Field label="Type" required>
            {(id) => (
              <Controller
                control={form.control}
                name="zone_type"
                render={({ field }) => (
                  <SimpleSelect id={id} value={field.value} onChange={field.onChange} options={enumOptions(ZONE_TYPES)} />
                )}
              />
            )}
          </Field>
          <Field label="Maximum dwell (minutes)" error={errors.max_dwell_minutes?.message} hint="Optional; used for prolonged-presence indicators">
            {(id, d) => <Input id={id} inputMode="numeric" aria-describedby={d} {...form.register("max_dwell_minutes")} />}
          </Field>
          <Field label="Description">{(id) => <Textarea id={id} rows={2} {...form.register("description")} />}</Field>
          <Controller
            control={form.control}
            name="is_restricted"
            render={({ field }) => (
              <label className="flex items-center gap-2 text-sm">
                <Switch checked={field.value} onCheckedChange={field.onChange} /> Restricted area
              </label>
            )}
          />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {save.isPending && <Loader2 className="animate-spin" />} Save
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ZonesView() {
  const { can } = useAuth();
  const query = useZones(true);
  const [editing, setEditing] = useState<Zone | null>(null);
  const [open, setOpen] = useState(false);
  useLayoutEffect(() => () => setOpen(false), []);
  const toggle = useAction((z: Zone) => api(`/zones/${z.id}`, { method: "PATCH", body: { is_active: !z.is_active } }), {
    success: "Zone updated",
    invalidate: [["zones"]],
  });

  const columns: Column<Zone>[] = [
    {
      key: "name",
      header: "Zone",
      cell: (z) => (
        <div>
          <p className="font-medium">{z.name}</p>
          {z.description && <p className="max-w-md truncate text-xs text-muted-foreground">{z.description}</p>}
        </div>
      ),
    },
    { key: "type", header: "Type", cell: (z) => humanize(z.zone_type) },
    { key: "dwell", header: "Max dwell", cell: (z) => (z.max_dwell_minutes ? `${z.max_dwell_minutes} min` : "—"), hideOnMobile: true },
    { key: "restricted", header: "Access", cell: (z) => (z.is_restricted ? <StatusBadge value="HIGH" label="Restricted" /> : "Open"), hideOnMobile: true },
    { key: "status", header: "Status", cell: (z) => <StatusBadge value={z.is_active ? "ACTIVE" : "INACTIVE"} /> },
  ];
  if (can(P.ZONES_WRITE)) {
    columns.push({
      key: "actions",
      header: <span className="sr-only">Actions</span>,
      className: "text-right",
      cell: (z) => (
        <div className="flex justify-end gap-1">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              setEditing(z);
              setOpen(true);
            }}
          >
            Edit
          </Button>
          <ConfirmDialog
            trigger={<Button variant="ghost" size="sm">{z.is_active ? "Disable" : "Enable"}</Button>}
            title={z.is_active ? `Disable ${z.name}?` : `Enable ${z.name}?`}
            description={
              z.is_active
                ? "Cameras stop reporting into this zone after their next configuration sync. History is kept."
                : "The zone becomes available to cameras again."
            }
            confirmLabel={z.is_active ? "Disable" : "Enable"}
            destructive={z.is_active}
            onConfirm={() => toggle.mutate(z)}
          />
        </div>
      ),
    });
  }

  return (
    <>
      <PageHeader
        title="Zones"
        description="Physical areas used for entry/exit and indoor movement. Default zones are created when the system is set up."
        actions={
          can(P.ZONES_WRITE) && (
            <Button
              onClick={() => {
                setEditing(null);
                setOpen(true);
              }}
            >
              <Plus /> Add zone
            </Button>
          )
        }
      />
      <div className="rounded-md border bg-card">
        <DataTable
          columns={columns}
          rows={query.data}
          rowKey={(z) => z.id}
          isPending={query.isPending}
          error={query.error}
          onRetry={() => query.refetch()}
        />
      </div>
      {open && <ZoneDialog zone={editing} open={open} onOpenChange={setOpen} />}
    </>
  );
}

export default function ZonesPage() {
  return (
    <RequirePermission perms={[P.ZONES_READ]}>
      <ZonesView />
    </RequirePermission>
  );
}

