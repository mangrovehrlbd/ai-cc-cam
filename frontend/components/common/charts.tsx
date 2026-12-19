"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const AXIS = { fontSize: 11, fill: "var(--muted-foreground)" };
const TOOLTIP = {
  contentStyle: {
    borderRadius: 4,
    border: "1px solid var(--border)",
    fontSize: 12,
    boxShadow: "none",
  },
  cursor: { fill: "var(--muted)" },
};

export type Series = { key: string; label: string; color: string };

/** Vertical bars, optionally stacked, for time buckets or categories. */
export function ColumnChart({
  data,
  xKey,
  series,
  height = 220,
  stacked,
}: {
  data: Record<string, unknown>[];
  xKey: string;
  series: Series[];
  height?: number;
  stacked?: boolean;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
        <CartesianGrid vertical={false} stroke="var(--border)" />
        <XAxis dataKey={xKey} tick={AXIS} tickLine={false} axisLine={false} interval="preserveStartEnd" />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} allowDecimals={false} />
        <Tooltip {...TOOLTIP} />
        {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} iconType="square" iconSize={8} />}
        {series.map((s) => (
          <Bar key={s.key} dataKey={s.key} name={s.label} fill={s.color} stackId={stacked ? "a" : undefined} maxBarSize={28} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Horizontal bars for ranked lists (zones, employees). */
export function RankChart({
  data,
  labelKey,
  valueKey,
  valueLabel,
  color = "var(--chart-1)",
  height,
}: {
  data: Record<string, unknown>[];
  labelKey: string;
  valueKey: string;
  valueLabel: string;
  color?: string;
  height?: number;
}) {
  return (
    <ResponsiveContainer width="100%" height={height ?? Math.max(120, data.length * 30 + 20)}>
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 16, left: 8, bottom: 4 }}>
        <CartesianGrid horizontal={false} stroke="var(--border)" />
        <XAxis type="number" tick={AXIS} tickLine={false} axisLine={false} allowDecimals={false} />
        <YAxis type="category" dataKey={labelKey} tick={AXIS} tickLine={false} axisLine={false} width={120} />
        <Tooltip {...TOOLTIP} />
        <Bar dataKey={valueKey} name={valueLabel} fill={color} maxBarSize={18} />
      </BarChart>
    </ResponsiveContainer>
  );
}
