"use client";

import { useLayoutEffect, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Controller, useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { DataTable, Pagination, type Column } from "@/components/common/data-table";
import { EmployeePicker } from "@/components/common/employee-picker";
import { Field, FilterBar, FilterItem, SimpleSelect } from "@/components/common/form-controls";
import { StatusBadge } from "@/components/common/status-badge";
import { api } from "@/lib/api/client";
import type { Page, Role, User } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-provider";
import { fmtRelative, humanize } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import { PASSWORD_HINT, passwordSchema } from "@/features/account/change-password";

function useRoles() {
  return useQuery({ queryKey: ["roles"], queryFn: () => api<Role[]>("/roles"), staleTime: 5 * 60_000 });
}

const baseSchema = z.object({
  email: z.email("Enter a valid email"),
  full_name: z.string().trim().min(1, "Name is required").max(150),
  role: z.string().min(1, "Choose a role"),
  employee_id: z.string(),
  is_active: z.boolean(),
  password: z.string(),
});
type Values = z.infer<typeof baseSchema>;

function UserDialog({ user, onClose }: { user: User | null; onClose: () => void }) {
  const roles = useRoles();
  const schema = user
    ? baseSchema
    : baseSchema.superRefine((v, ctx) => {
        const r = passwordSchema.safeParse(v.password);
        if (!r.success) ctx.addIssue({ code: "custom", path: ["password"], message: r.error.issues[0].message });
      });
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      email: user?.email ?? "",
      full_name: user?.full_name ?? "",
      role: user?.role ?? "",
      employee_id: user?.employee_id ?? "",
      is_active: user?.is_active ?? true,
      password: "",
    },
  });
  const save = useAction(
    (v: Values) =>
      user
        ? api(`/users/${user.id}`, {
            method: "PATCH",
            body: { full_name: v.full_name, role: v.role, employee_id: v.employee_id || null, is_active: v.is_active },
          })
        : api("/users", {
            method: "POST",
            body: { email: v.email, full_name: v.full_name, role: v.role, employee_id: v.employee_id || null, password: v.password },
          }),
    { success: user ? "User updated" : "User created", invalidate: [["users"]], onSuccess: onClose },
  );
  const { errors } = form.formState;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{user ? "Edit user" : "Add user"}</DialogTitle>
          <DialogDescription>
            Users sign in to the console or the employee portal. Link an employee record to let the user see their own movements.
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={form.handleSubmit((v) => save.mutate(v))} noValidate>
          <Field label="Email" required error={errors.email?.message}>
            {(id) => <Input id={id} type="email" disabled={!!user} autoComplete="off" {...form.register("email")} />}
          </Field>
          <Field label="Full name" required error={errors.full_name?.message}>
            {(id) => <Input id={id} {...form.register("full_name")} />}
          </Field>
          <Field label="Role" required error={errors.role?.message}>
            {(id) => (
              <Controller
                control={form.control}
                name="role"
                render={({ field }) => (
                  <SimpleSelect
                    id={id}
                    value={field.value}
                    onChange={field.onChange}
                    placeholder="Select a role"
                    options={(roles.data ?? []).map((r) => ({ value: r.name, label: humanize(r.name) }))}
                  />
                )}
              />
            )}
          </Field>
          <Field label="Linked employee" hint="Required for the employee portal">
            {(id) => (
              <Controller
                control={form.control}
                name="employee_id"
                render={({ field }) => <EmployeePicker id={id} value={field.value} onChange={field.onChange} placeholder="None" />}
              />
            )}
          </Field>
          {user ? (
            <Controller
              control={form.control}
              name="is_active"
              render={({ field }) => (
                <label className="flex items-center gap-2 text-sm">
                  <Switch checked={field.value} onCheckedChange={field.onChange} /> Account active
                </label>
              )}
            />
          ) : (
            <Field label="Initial password" required error={errors.password?.message} hint={PASSWORD_HINT}>
              {(id, d) => <Input id={id} type="password" autoComplete="new-password" aria-describedby={d} {...form.register("password")} />}
            </Field>
          )}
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

function ResetPasswordDialog({ user, onClose }: { user: User; onClose: () => void }) {
  const schema = z.object({ new_password: passwordSchema });
  const form = useForm<{ new_password: string }>({ resolver: zodResolver(schema), defaultValues: { new_password: "" } });
  const save = useAction((v: { new_password: string }) => api(`/users/${user.id}/reset-password`, { method: "POST", body: v }), {
    success: "Password reset",
    onSuccess: onClose,
  });
  const err = form.formState.errors.new_password?.message;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Reset password</DialogTitle>
          <DialogDescription>Set a new password for {user.full_name}. Share it through a secure channel.</DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={form.handleSubmit((v) => save.mutate(v))} noValidate>
          <Field label="New password" required error={err} hint={PASSWORD_HINT}>
            {(id, d) => <Input id={id} type="password" autoComplete="new-password" aria-describedby={d} {...form.register("new_password")} />}
          </Field>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {save.isPending && <Loader2 className="animate-spin" />} Reset password
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function UsersSettings() {
  const { user: me } = useAuth();
  const roles = useRoles();
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [page, setPage] = useState(1);
  const [dialog, setDialog] = useState<{ kind: "edit" | "reset"; user: User | null } | null>(null);
  useLayoutEffect(() => () => setDialog(null), []);
  const query = useQuery({
    queryKey: ["users", { q, role, page }],
    queryFn: () => api<Page<User>>("/users", { query: { q, role, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });

  const columns: Column<User>[] = [
    {
      key: "name",
      header: "User",
      cell: (u) => (
        <div>
          <p className="font-medium">
            {u.full_name} {u.id === me?.id && <span className="text-xs text-muted-foreground">(you)</span>}
          </p>
          <p className="text-xs text-muted-foreground">{u.email}</p>
        </div>
      ),
    },
    { key: "role", header: "Role", cell: (u) => humanize(u.role) },
    { key: "employee", header: "Employee link", cell: (u) => (u.employee_id ? "Linked" : "—"), hideOnMobile: true },
    { key: "login", header: "Last sign-in", cell: (u) => (u.last_login_at ? fmtRelative(u.last_login_at) : "Never"), hideOnMobile: true },
    { key: "status", header: "Status", cell: (u) => <StatusBadge value={u.is_active ? "ACTIVE" : "INACTIVE"} /> },
    {
      key: "actions",
      header: <span className="sr-only">Actions</span>,
      className: "text-right",
      cell: (u) => (
        <div className="flex justify-end gap-1">
          <Button variant="ghost" size="sm" onClick={() => setDialog({ kind: "edit", user: u })}>
            Edit
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setDialog({ kind: "reset", user: u })}>
            Reset password
          </Button>
        </div>
      ),
    },
  ];

  return (
    <div className="rounded-md border bg-card">
      <FilterBar>
        <FilterItem label="Search" className="min-w-56">
          <Input
            placeholder="Name or email"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setPage(1);
            }}
          />
        </FilterItem>
        <FilterItem label="Role">
          <SimpleSelect
            value={role}
            onChange={(v) => {
              setRole(v);
              setPage(1);
            }}
            allLabel="All roles"
            options={(roles.data ?? []).map((r) => ({ value: r.name, label: humanize(r.name) }))}
          />
        </FilterItem>
        <Button className="ml-auto" onClick={() => setDialog({ kind: "edit", user: null })}>
          <Plus /> Add user
        </Button>
      </FilterBar>
      <DataTable
        columns={columns}
        rows={query.data?.items}
        rowKey={(u) => u.id}
        isPending={query.isPending}
        error={query.error}
        onRetry={() => query.refetch()}
      />
      {query.data && <Pagination page={query.data.page} pages={query.data.pages} total={query.data.total} onPage={setPage} />}
      {dialog?.kind === "edit" && <UserDialog user={dialog.user} onClose={() => setDialog(null)} />}
      {dialog?.kind === "reset" && dialog.user && <ResetPasswordDialog user={dialog.user} onClose={() => setDialog(null)} />}
    </div>
  );
}

export function RolesSettings() {
  const { can } = useAuth();
  const roles = useRoles();
  const perms = useQuery({ queryKey: ["roles", "permissions"], queryFn: () => api<string[]>("/roles/permissions"), staleTime: Infinity });
  const [selected, setSelected] = useState<string>("");
  const [draft, setDraft] = useState<Set<string> | null>(null);
  const role = roles.data?.find((r) => r.id === selected) ?? roles.data?.[0];
  const current = draft ?? new Set(role?.permissions ?? []);
  const locked = !role || role.name === "ADMIN" || !can("users:manage");
  const save = useAction(
    () => api<Role>(`/roles/${role!.id}`, { method: "PUT", body: { permissions: [...current] } }),
    { success: "Role updated", invalidate: [["roles"]], onSuccess: () => setDraft(null) },
  );

  const groups = new Map<string, string[]>();
  (perms.data ?? []).forEach((p) => {
    const [area] = p.split(":");
    groups.set(area, [...(groups.get(area) ?? []), p]);
  });

  return (
    <div className="grid gap-4 md:grid-cols-[200px_1fr]">
      <div className="h-fit rounded-md border bg-card p-1">
        {(roles.data ?? []).map((r) => (
          <button
            key={r.id}
            type="button"
            onClick={() => {
              setSelected(r.id);
              setDraft(null);
            }}
            className={`flex w-full items-center justify-between rounded px-3 py-2 text-left text-sm ${
              r.id === role?.id ? "bg-muted font-medium" : "hover:bg-muted/60"
            }`}
          >
            {humanize(r.name)}
            <span className="text-xs text-muted-foreground tabular">{r.permissions.length}</span>
          </button>
        ))}
      </div>
      {role && (
        <div className="rounded-md border bg-card">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
            <div>
              <p className="text-sm font-semibold">{humanize(role.name)}</p>
              <p className="text-xs text-muted-foreground">
                {role.name === "ADMIN" ? "Administrators always have every permission." : role.description || "Custom role"}
              </p>
            </div>
            {!locked && (
              <div className="flex gap-2">
                <Button variant="ghost" size="sm" disabled={!draft} onClick={() => setDraft(null)}>
                  Discard
                </Button>
                <Button size="sm" disabled={!draft || save.isPending} onClick={() => save.mutate(undefined)}>
                  {save.isPending && <Loader2 className="animate-spin" />} Save
                </Button>
              </div>
            )}
          </div>
          <div className="grid gap-x-6 gap-y-4 p-4 sm:grid-cols-2 lg:grid-cols-3">
            {[...groups.entries()].map(([area, list]) => (
              <fieldset key={area}>
                <legend className="mb-1.5 text-xs font-medium uppercase text-muted-foreground">{humanize(area)}</legend>
                {list.map((p) => (
                  <label key={p} className="flex items-center gap-2 py-0.5 text-sm">
                    <input
                      type="checkbox"
                      className="size-3.5 accent-foreground"
                      disabled={locked}
                      checked={role.name === "ADMIN" || current.has(p)}
                      onChange={(e) => {
                        const next = new Set(current);
                        if (e.target.checked) next.add(p);
                        else next.delete(p);
                        setDraft(next);
                      }}
                    />
                    {humanize(p.split(":")[1])}
                  </label>
                ))}
              </fieldset>
            ))}
          </div>
          {role.name === "EMPLOYEE" && (
            <p className="border-t px-4 py-2 text-xs text-muted-foreground">
              Employees should only hold “own” permissions. Granting console permissions exposes other employees’ records.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
