"use client";

import { use, useEffect } from "react";
import { browser } from "react-dom";
import { useRouter } from "next/navigation";
import { ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "./auth-provider";
import type { Permission } from "./permissions";

/**
 * Renders its children only in the browser, for a signed-in user that may use this area.
 * Tokens live in browser storage, so authenticated pages are never prerendered on the server.
 */
export function AuthGate({
  area,
  children,
  fallback,
}: {
  area: "console" | "portal";
  children: React.ReactNode;
  fallback: React.ReactNode;
}) {
  use(browser("Authenticated pages use tokens kept in browser storage."));
  const { status, isConsoleUser, user } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (status === "anonymous") router.replace("/login");
    // Employees using a console URL go to their portal.
    else if (status === "authenticated" && area === "console" && !isConsoleUser) router.replace("/employee-portal");
  }, [status, area, isConsoleUser, router]);

  if (status !== "authenticated" || !user) return fallback;
  if (area === "console" && !isConsoleUser) return fallback;
  return children;
}

/** Hides a page (or block) the current user has no permission for. */
export function RequirePermission({ perms, children }: { perms: Permission[]; children: React.ReactNode }) {
  const { can } = useAuth();
  if (can(...perms)) return children;
  return (
    <div className="flex flex-col items-center justify-center gap-3 rounded-md border border-dashed p-12 text-center">
      <ShieldAlert className="size-6 text-muted-foreground" />
      <div>
        <p className="font-medium">You do not have access to this page</p>
        <p className="text-sm text-muted-foreground">Ask an administrator if you need this permission.</p>
      </div>
      <Button variant="outline" size="sm" onClick={() => history.back()}>
        Go back
      </Button>
    </div>
  );
}
