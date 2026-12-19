"use client";

import { useLayoutEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { DataTable, type Column } from "@/components/common/data-table";
import { Field } from "@/components/common/form-controls";
import { StatusBadge } from "@/components/common/status-badge";
import { api } from "@/lib/api/client";
import type { Department } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { useAction } from "@/lib/hooks";

const schema = z.object({
  name: z.string().trim().min(1, "Name is required").max(120),
  code: z.string().trim().min(1, "Code is required").max(30).regex(/^[A-Za-z0-9_-]+$/, "Letters, digits, - and _ only"),
  description: z.string().max(1000),
});
type Values = z.infer<typeof schema>;

function DepartmentDialog({ dept, onClose }: { dept: Department | null; onClose: () => void }) {
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { name: dept?.name ?? "", code: dept?.code ?? "", description: dept?.description ?? "" },
  });
  const save = useAction(
    (v: Values) => {
      const body = { ...v, description: v.description || null };
      return dept ? api(`/departments/${dept.id}`, { method: "PATCH", body }) : api("/departments", { method: "POST", body });
    },
    { success: dept ? "Department updated" : "Department created", invalidate: [["departments"]], onSuccess: onClose },
  );
  const { errors } = form.formState;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{dept ? "Edit department" : "Add department"}</DialogTitle>
          <DialogDescription>Departments group employees for filtering and reports.</DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={form.handleSubmit((v) => save.mutate(v))} noValidate>
          <Field label="Name" required error={errors.name?.message}>
            {(id) => <Input id={id} {...form.register("name")} />}
          </Field>
          <Field label="Code" required error={errors.code?.message}>
            {(id) => <Input id={id} {...form.register("code")} />}
          </Field>
          <Field label="Description">{(id) => <Textarea id={id} rows={2} {...form.register("description")} />}</Field>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>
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

export function DepartmentsSettings() {
  const { can } = useAuth();
  const writable = can(P.DEPARTMENTS_WRITE);
  const query = useQuery({
    queryKey: ["departments", "all"],
    queryFn: () => api<Department[]>("/departments", { query: { include_inactive: true } }),
  });
  const [dialog, setDialog] = useState<{ dept: Department | null } | null>(null);
  useLayoutEffect(() => () => setDialog(null), []);
  const toggle = useAction((d: Department) => api(`/departments/${d.id}`, { method: "PATCH", body: { is_active: !d.is_active } }), {
    success: "Department updated",
    invalidate: [["departments"]],
  });

  const columns: Column<Department>[] = [
    { key: "name", header: "Department", cell: (d) => <span className="font-medium">{d.name}</span> },
    { key: "code", header: "Code", cell: (d) => <code className="text-xs">{d.code}</code> },
    { key: "desc", header: "Description", cell: (d) => d.description || "—", hideOnMobile: true },
    { key: "status", header: "Status", cell: (d) => <StatusBadge value={d.is_active ? "ACTIVE" : "INACTIVE"} /> },
  ];
  if (writable)
    columns.push({
      key: "actions",
      header: <span className="sr-only">Actions</span>,
      className: "text-right",
      cell: (d) => (
        <div className="flex justify-end gap-1">
          <Button variant="ghost" size="sm" onClick={() => setDialog({ dept: d })}>
            Edit
          </Button>
          <Button variant="ghost" size="sm" onClick={() => toggle.mutate(d)}>
            {d.is_active ? "Disable" : "Enable"}
          </Button>
        </div>
      ),
    });

  return (
    <div className="rounded-md border bg-card">
      {writable && (
        <div className="flex justify-end border-b p-3">
          <Button onClick={() => setDialog({ dept: null })}>
            <Plus /> Add department
          </Button>
        </div>
      )}
      <DataTable columns={columns} rows={query.data} rowKey={(d) => d.id} isPending={query.isPending} error={query.error} onRetry={() => query.refetch()} />
      {dialog && <DepartmentDialog dept={dialog.dept} onClose={() => setDialog(null)} />}
    </div>
  );
}
