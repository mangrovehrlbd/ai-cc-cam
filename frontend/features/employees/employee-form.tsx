"use client";

import { Controller, useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Field, SimpleSelect } from "@/components/common/form-controls";
import { useDepartments, useZones } from "@/lib/api/queries";
import type { Employee } from "@/lib/api/types";

const optional = <T extends z.ZodType>(schema: T) => schema.or(z.literal(""));

export const employeeSchema = z.object({
  employee_code: z
    .string()
    .trim()
    .min(1, "Employee ID is required")
    .max(50)
    .regex(/^[A-Za-z0-9_\-./]+$/, "Letters, numbers and - _ . / only"),
  full_name: z.string().trim().min(1, "Name is required").max(150),
  department_id: z.string(),
  designation: z.string().trim().max(120),
  email: optional(z.email("Enter a valid email")),
  phone: optional(z.string().regex(/^[0-9+\-() ]{3,40}$/, "Digits, spaces and + - ( ) only")),
  address: z.string().trim().max(1000),
  joined_on: z.string(),
  designated_zone_id: z.string(),
});
export type EmployeeValues = z.infer<typeof employeeSchema>;

export function toFormValues(e?: Employee): EmployeeValues {
  return {
    employee_code: e?.employee_code ?? "",
    full_name: e?.full_name ?? "",
    department_id: e?.department_id ?? "",
    designation: e?.designation ?? "",
    email: e?.email ?? "",
    phone: e?.phone ?? "",
    address: e?.address ?? "",
    joined_on: e?.joined_on ?? "",
    designated_zone_id: e?.designated_zone_id ?? "",
  };
}

export function EmployeeForm({
  initial,
  submitLabel,
  onSubmit,
  onCancel,
  lockCode,
}: {
  initial?: Employee;
  submitLabel: string;
  onSubmit: (values: EmployeeValues) => Promise<unknown>;
  onCancel?: () => void;
  lockCode?: boolean;
}) {
  const departments = useDepartments();
  const zones = useZones();
  const form = useForm<EmployeeValues>({ resolver: zodResolver(employeeSchema), defaultValues: toFormValues(initial) });
  const { errors, isSubmitting } = form.formState;
  const reg = form.register;

  return (
    <form onSubmit={form.handleSubmit((v) => onSubmit(v).catch(() => undefined))} className="grid gap-4 sm:grid-cols-2" noValidate>
      <Field label="Employee ID" required error={errors.employee_code?.message} hint={lockCode ? "The ID cannot be changed" : undefined}>
        {(id, d) => <Input id={id} aria-describedby={d} disabled={lockCode} aria-invalid={!!errors.employee_code} {...reg("employee_code")} />}
      </Field>
      <Field label="Full name" required error={errors.full_name?.message}>
        {(id, d) => <Input id={id} aria-describedby={d} aria-invalid={!!errors.full_name} {...reg("full_name")} />}
      </Field>
      <Field label="Department">
        {(id) => (
          <Controller
            control={form.control}
            name="department_id"
            render={({ field }) => (
              <SimpleSelect
                id={id}
                value={field.value}
                onChange={field.onChange}
                noneLabel="No department"
                options={(departments.data ?? []).map((d) => ({ value: d.id, label: d.name }))}
              />
            )}
          />
        )}
      </Field>
      <Field label="Designation" error={errors.designation?.message}>
        {(id, d) => <Input id={id} aria-describedby={d} {...reg("designation")} />}
      </Field>
      <Field label="Email" error={errors.email?.message}>
        {(id, d) => <Input id={id} type="email" aria-describedby={d} aria-invalid={!!errors.email} {...reg("email")} />}
      </Field>
      <Field label="Phone" error={errors.phone?.message}>
        {(id, d) => <Input id={id} type="tel" aria-describedby={d} aria-invalid={!!errors.phone} {...reg("phone")} />}
      </Field>
      <Field label="Joined on">
        {(id) => <Input id={id} type="date" {...reg("joined_on")} />}
      </Field>
      <Field label="Designated zone" hint="Used for zone-absence indicators">
        {(id) => (
          <Controller
            control={form.control}
            name="designated_zone_id"
            render={({ field }) => (
              <SimpleSelect
                id={id}
                value={field.value}
                onChange={field.onChange}
                noneLabel="None"
                options={(zones.data ?? []).map((z) => ({ value: z.id, label: z.name }))}
              />
            )}
          />
        )}
      </Field>
      <Field label="Address" className="sm:col-span-2" error={errors.address?.message}>
        {(id, d) => <Textarea id={id} rows={2} aria-describedby={d} {...reg("address")} />}
      </Field>
      <div className="flex justify-end gap-2 sm:col-span-2">
        {onCancel && (
          <Button type="button" variant="outline" onClick={onCancel}>
            Cancel
          </Button>
        )}
        <Button type="submit" disabled={isSubmitting}>
          {isSubmitting && <Loader2 className="animate-spin" />}
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
