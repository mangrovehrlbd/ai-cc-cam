"use client";

import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Field } from "@/components/common/form-controls";
import { api } from "@/lib/api/client";
import { useAction } from "@/lib/hooks";

/** Mirrors the backend policy: at least 10 characters and three of lower, upper, digit, symbol. */
export const passwordSchema = z
  .string()
  .min(10, "At least 10 characters")
  .max(256)
  .refine(
    (v) => [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(v)).length >= 3,
    "Use at least three of: lowercase, uppercase, digit, symbol",
  );
export const PASSWORD_HINT = "At least 10 characters with three of: lowercase, uppercase, digit, symbol.";

const schema = z
  .object({
    current_password: z.string().min(1, "Enter your current password"),
    new_password: passwordSchema,
    confirm: z.string(),
  })
  .refine((v) => v.new_password === v.confirm, { path: ["confirm"], message: "Passwords do not match" })
  .refine((v) => v.new_password !== v.current_password, { path: ["new_password"], message: "Must differ from the current password" });
type Values = z.infer<typeof schema>;

export function ChangePasswordForm() {
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { current_password: "", new_password: "", confirm: "" } });
  const save = useAction(
    (v: Values) => api("/auth/change-password", { method: "POST", body: { current_password: v.current_password, new_password: v.new_password } }),
    { success: "Password changed", onSuccess: () => form.reset() },
  );
  const { errors } = form.formState;
  return (
    <form className="grid max-w-sm gap-4" onSubmit={form.handleSubmit((v) => save.mutate(v))} noValidate>
      <Field label="Current password" error={errors.current_password?.message}>
        {(id) => <Input id={id} type="password" autoComplete="current-password" {...form.register("current_password")} />}
      </Field>
      <Field label="New password" error={errors.new_password?.message} hint={PASSWORD_HINT}>
        {(id, d) => <Input id={id} type="password" autoComplete="new-password" aria-describedby={d} {...form.register("new_password")} />}
      </Field>
      <Field label="Confirm new password" error={errors.confirm?.message}>
        {(id) => <Input id={id} type="password" autoComplete="new-password" {...form.register("confirm")} />}
      </Field>
      <div>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Loader2 className="animate-spin" />} Change password
        </Button>
      </div>
    </form>
  );
}
