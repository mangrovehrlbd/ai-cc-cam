import { Suspense } from "react";
import { ConsoleShell } from "@/components/layout/console-shell";
import { FullPageLoader } from "@/components/layout/full-page-loader";
import { AuthGate } from "@/lib/auth/auth-gate";
import { LiveFeedProvider } from "@/lib/live/live-feed";

/** Waits for the browser on purpose: the session is read from browser storage. */
export const instant = false;

/** Management console: staff with dashboard access only. Rendered in the browser after sign-in. */
export default function ConsoleLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<FullPageLoader />}>
      <AuthGate area="console" fallback={<FullPageLoader />}>
        <LiveFeedProvider>
          <ConsoleShell>{children}</ConsoleShell>
        </LiveFeedProvider>
      </AuthGate>
    </Suspense>
  );
}
