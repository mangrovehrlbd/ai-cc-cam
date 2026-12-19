import type { Submission } from "@/lib/api/types";
import { fmtDateTime } from "@/lib/format";

const signed = (m?: unknown) => (typeof m === "number" ? `${m > 0 ? "+" : ""}${Math.round(m)} min` : "—");

/** Reported (submitted) vs detected (CCTV) times. Differences are indicators for review, not findings. */
export function ComparisonTable({ s }: { s: Submission }) {
  const d = (s.comparison_details ?? {}) as Record<string, unknown>;
  const rows: [string, string, string, string][] = [
    ["Departure", fmtDateTime(s.departure_at), fmtDateTime(s.actual_departure_at), signed(d.departure_deviation_minutes)],
    ["Return", fmtDateTime(s.expected_return_at), fmtDateTime(s.actual_return_at), signed(d.return_deviation_minutes)],
    [
      "Duration",
      typeof d.planned_duration_minutes === "number" ? `${Math.round(d.planned_duration_minutes)} min` : "—",
      typeof d.actual_duration_minutes === "number"
        ? `${Math.round(d.actual_duration_minutes)} min`
        : typeof d.outside_for_minutes === "number"
          ? `${Math.round(d.outside_for_minutes)} min so far`
          : "—",
      "",
    ],
  ];
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-muted-foreground">
            <th className="py-1.5 pr-3 font-medium" />
            <th className="py-1.5 pr-3 font-medium">Reported</th>
            <th className="py-1.5 pr-3 font-medium">Detected</th>
            <th className="py-1.5 font-medium">Difference</th>
          </tr>
        </thead>
        <tbody className="divide-y">
          {rows.map(([label, a, b, diff]) => (
            <tr key={label}>
              <td className="py-1.5 pr-3 text-muted-foreground">{label}</td>
              <td className="py-1.5 pr-3 tabular">{a}</td>
              <td className="py-1.5 pr-3 tabular">{b}</td>
              <td className="py-1.5 tabular">{diff}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-xs text-muted-foreground">
        Tolerance {typeof d.tolerance_minutes === "number" ? `${d.tolerance_minutes} min` : "per settings"}. Differences are automated
        indicators from camera data and need human judgement; they are not evidence of misconduct.
      </p>
    </div>
  );
}
