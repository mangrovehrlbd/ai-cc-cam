"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Field } from "@/components/common/form-controls";
import { Logo } from "@/components/layout/full-page-loader";
import { errorMessage } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";
import { CONSOLE_PERMISSION } from "@/lib/auth/permissions";

const schema = z.object({
  email: z.email("Enter a valid email address"),
  password: z.string().min(1, "Enter your password"),
});
type Values = z.infer<typeof schema>;

export default function LoginPage() {
  const { login, status, isConsoleUser } = useAuth();
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { email: "", password: "" } });

  useEffect(() => {
    if (status === "authenticated") router.replace(isConsoleUser ? "/dashboard" : "/employee-portal");
  }, [status, isConsoleUser, router]);

  const onSubmit = form.handleSubmit(async (values) => {
    setError(null);
    try {
      const me = await login(values.email, values.password);
      router.replace(me.permissions.includes(CONSOLE_PERMISSION) ? "/dashboard" : "/employee-portal");
    } catch (e) {
      setError(errorMessage(e));
    }
  });

  const { errors, isSubmitting } = form.formState;
  return (
    <div className="flex min-h-svh items-center justify-center bg-muted/40 p-4">
      <div className="w-full max-w-sm space-y-6">
        <Logo />
        <div className="rounded-md border bg-background p-6 shadow-xs">
          <h1 className="text-lg font-semibold">Sign in</h1>
          <p className="mb-5 text-sm text-muted-foreground">Use the account issued by your administrator.</p>
          <form onSubmit={onSubmit} className="space-y-4" noValidate>
            <Field label="Email" error={errors.email?.message}>
              {(id, d) => (
                <Input id={id} type="email" autoComplete="username" aria-describedby={d} aria-invalid={!!errors.email} {...form.register("email")} />
              )}
            </Field>
            <Field label="Password" error={errors.password?.message}>
              {(id, d) => (
                <Input
                  id={id}
                  type="password"
                  autoComplete="current-password"
                  aria-describedby={d}
                  aria-invalid={!!errors.password}
                  {...form.register("password")}
                />
              )}
            </Field>
            {error && (
              <p role="alert" className="rounded-sm border border-brand/30 bg-brand/5 px-3 py-2 text-sm text-brand">
                {error}
              </p>
            )}
            <Button type="submit" className="w-full" size="lg" disabled={isSubmitting}>
              {isSubmitting && <Loader2 className="animate-spin" />} Sign in
            </Button>
          </form>
        </div>
        <p className="text-center text-xs text-muted-foreground">
          Movement data is collected for workplace safety and operations. It is independent of the attendance system.
        </p>
      </div>
    </div>
  );
}
