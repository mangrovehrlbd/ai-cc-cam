import Link from "next/link";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/** Compact KPI tile. `tone="alert"` highlights a non-zero value in the accent colour. */
export function StatCard({
  label,
  value,
  hint,
  href,
  tone,
  loading,
}: {
  label: string;
  value?: number | string;
  hint?: string;
  href?: string;
  tone?: "alert";
  loading?: boolean;
}) {
  const body = (
    <div className="flex h-full flex-col justify-between gap-2 rounded-md border bg-card p-3 transition-colors hover:bg-muted/40">
      <p className="text-xs text-muted-foreground">{label}</p>
      {loading ? (
        <Skeleton className="h-7 w-14" />
      ) : (
        <p
          className={cn(
            "text-2xl font-semibold tabular leading-none",
            tone === "alert" && typeof value === "number" && value > 0 && "text-brand",
          )}
        >
          {value ?? "—"}
        </p>
      )}
      {hint && <p className="truncate text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
  return href ? (
    <Link href={href} className="block focus-visible:outline-2 focus-visible:outline-ring rounded-md">
      {body}
    </Link>
  ) : (
    body
  );
}
