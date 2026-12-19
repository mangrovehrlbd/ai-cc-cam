"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Loader2, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { Section } from "@/components/common/page-header";
import { QueryState } from "@/components/common/states";
import { api } from "@/lib/api/client";
import type { Setting } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { fmtDateTime, humanize } from "@/lib/format";
import { useAction } from "@/lib/hooks";

/** Display grouping and units. Bounds and types are enforced by the backend. */
const GROUPS: { title: string; description: string; keys: string[] }[] = [
  {
    title: "Identity and detection",
    description: "Low-confidence matches stay Unknown or Pending Review; they are never auto-attributed.",
    keys: ["face_match_min_confidence", "unknown_person_min_confidence", "event_dedupe_seconds", "camera_offline_after_seconds"],
  },
  {
    title: "Alert thresholds",
    description: "Alerts are indicators for human review, not disciplinary decisions.",
    keys: [
      "prolonged_outside_minutes",
      "frequent_exit_count",
      "break_max_minutes",
      "designated_zone_absence_minutes",
      "submission_match_tolerance_minutes",
      "phone_activity_alerts_enabled",
      "phone_activity_min_confidence",
    ],
  },
  {
    title: "Data retention",
    description: "Expired data is removed by the scheduled maintenance job.",
    keys: ["retention_detection_events_days", "retention_evidence_days", "retention_audit_logs_days", "retention_resolved_alerts_days"],
  },
];

function unit(key: string) {
  if (key.endsWith("_confidence")) return "0 – 1";
  if (key.endsWith("_minutes")) return "minutes";
  if (key.endsWith("_seconds")) return "seconds";
  if (key.endsWith("_days")) return "days";
  if (key.endsWith("_count")) return "exits / day";
  return "";
}

export function ThresholdSettings() {
  const { can } = useAuth();
  const editable = can(P.SETTINGS_MANAGE);
  const query = useQuery({ queryKey: ["settings"], queryFn: () => api<Setting[]>("/settings") });
  const [draft, setDraft] = useState<Record<string, string | boolean>>({});

  const original = (s: Setting) => (typeof s.value === "boolean" ? s.value : String(s.value));
  const changed = Object.entries(draft).filter(([k, v]) => {
    const s = query.data?.find((x) => x.key === k);
    return s && original(s) !== v;
  });

  const save = useAction(
    () =>
      api<Setting[]>("/settings", {
        method: "PATCH",
        body: { values: Object.fromEntries(changed.map(([k, v]) => [k, typeof v === "boolean" ? v : Number(v)])) },
      }),
    { success: "Settings saved", invalidate: [["settings"]], onSuccess: () => setDraft({}) },
  );
  const runChecks = useAction(() => api("/maintenance/run-checks", { method: "POST" }), {
    success: "Monitoring checks completed",
    invalidate: [["alerts"], ["dashboard"], ["cameras"]],
  });
  const purge = useAction(() => api("/maintenance/purge", { method: "POST" }), { success: "Retention policy applied" });

  return (
    <QueryState query={query}>
      {(settings) => {
        const byKey = new Map(settings.map((s) => [s.key, s]));
        const grouped = new Set(GROUPS.flatMap((g) => g.keys));
        const groups = [...GROUPS];
        const other = settings.filter((s) => !grouped.has(s.key)).map((s) => s.key);
        if (other.length) groups.push({ title: "Other", description: "", keys: other });
        return (
          <div className="space-y-4">
            {groups.map((g) => (
              <Section key={g.title} title={g.title} description={g.description}>
                <div className="divide-y">
                  {g.keys.map((key) => {
                    const s = byKey.get(key);
                    if (!s) return null;
                    const value = draft[key] ?? original(s);
                    return (
                      <div key={key} className="grid gap-2 px-4 py-3 sm:grid-cols-[1fr_200px] sm:items-center">
                        <div>
                          <label htmlFor={`s-${key}`} className="text-sm font-medium">
                            {humanize(key)}
                          </label>
                          {key.startsWith("phone_activity") && (
                            <span className="ml-2 rounded-sm border px-1.5 py-0.5 text-[10px] font-medium uppercase text-muted-foreground">
                              Experimental
                            </span>
                          )}
                          <p className="text-xs text-muted-foreground">{s.description}</p>
                          {s.updated_at && <p className="text-xs text-muted-foreground">Last changed {fmtDateTime(s.updated_at)}</p>}
                        </div>
                        {typeof value === "boolean" ? (
                          <Switch
                            id={`s-${key}`}
                            checked={value}
                            disabled={!editable}
                            onCheckedChange={(v) => setDraft((d) => ({ ...d, [key]: v }))}
                          />
                        ) : (
                          <div className="flex items-center gap-2">
                            <Input
                              id={`s-${key}`}
                              inputMode="decimal"
                              value={value}
                              disabled={!editable}
                              className="tabular"
                              onChange={(e) => setDraft((d) => ({ ...d, [key]: e.target.value }))}
                            />
                            <span className="w-24 shrink-0 text-xs text-muted-foreground">{unit(key)}</span>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </Section>
            ))}
            {editable && (
              <div className="sticky bottom-0 flex flex-wrap items-center gap-2 rounded-md border bg-card p-3">
                <Button onClick={() => save.mutate(undefined)} disabled={!changed.length || save.isPending}>
                  {save.isPending && <Loader2 className="animate-spin" />} Save {changed.length > 0 && `(${changed.length})`}
                </Button>
                <Button variant="ghost" onClick={() => setDraft({})} disabled={!changed.length}>
                  <RotateCcw /> Discard
                </Button>
                <div className="ml-auto flex gap-2">
                  <Button variant="outline" onClick={() => runChecks.mutate(undefined)} disabled={runChecks.isPending}>
                    Run monitoring checks
                  </Button>
                  <ConfirmDialog
                    trigger={<Button variant="outline">Apply retention now</Button>}
                    title="Apply the retention policy now?"
                    description="Data older than the configured retention periods is permanently deleted. This cannot be undone."
                    confirmLabel="Delete expired data"
                    destructive
                    onConfirm={() => purge.mutate(undefined)}
                  />
                </div>
              </div>
            )}
          </div>
        );
      }}
    </QueryState>
  );
}
