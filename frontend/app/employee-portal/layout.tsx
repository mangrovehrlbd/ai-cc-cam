import { Suspense } from "react";
import type { Metadata } from "next";
import { FullPageLoader } from "@/components/layout/full-page-loader";
import { PortalShell } from "@/components/layout/portal-shell";
import { AuthGate } from "@/lib/auth/auth-gate";

export const metadata: Metadata = { title: "Employee portal" };

/** Waits for the browser on purpose: the session is read from browser storage. */
export const instant = false;

/** Employee self-service: own movements and outside-movement requests only. No CCTV footage. */
export default function PortalLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<FullPageLoader />}>
      <AuthGate area="portal" fallback={<FullPageLoader />}>
        <PortalShell>{children}</PortalShell>
      </AuthGate>
    </Suspense>
  );
}
