"use client";

import { useLayoutEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check, Copy, Loader2, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { DataTable, type Column } from "@/components/common/data-table";
import { Section } from "@/components/common/page-header";
import { StatusBadge } from "@/components/common/status-badge";
import { api } from "@/lib/api/client";
import type { ProcessingStatus, ServiceClient, ServiceClientCreated } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { fmtRelative } from "@/lib/format";
import { useAction } from "@/lib/hooks";

function KeyReveal({ created, onClose }: { created: ServiceClientCreated; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>API key for {created.name}</DialogTitle>
          <DialogDescription>
            This key is shown only once. Put it in the AI engine&apos;s <code>BACKEND_API_KEY</code> setting; it cannot be retrieved later.
          </DialogDescription>
        </DialogHeader>
        <div className="flex gap-2">
          <Input readOnly value={created.api_key} className="font-mono text-xs" onFocus={(e) => e.target.select()} />
          <Button
            variant="outline"
            size="icon"
            aria-label="Copy key"
            onClick={async () => {
              await navigator.clipboard.writeText(created.api_key);
              setCopied(true);
            }}
          >
            {copied ? <Check /> : <Copy />}
          </Button>
        </div>
        <div className="flex justify-end">
          <Button onClick={onClose}>Done</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function AiEngineSettings() {
  const { can } = useAuth();
  const manage = can(P.SERVICE_CLIENTS_MANAGE);
  const status = useQuery({
    queryKey: ["ai-service", "status"],
    queryFn: () => api<ProcessingStatus[]>("/ai-service/status"),
    refetchInterval: 30_000,
    enabled: can(P.CAMERAS_READ),
  });
  const clients = useQuery({ queryKey: ["service-clients"], queryFn: () => api<ServiceClient[]>("/service-clients"), enabled: manage });
  const [name, setName] = useState("");
  const [created, setCreated] = useState<ServiceClientCreated | null>(null);
  useLayoutEffect(() => () => setCreated(null), []);
  const invalidate = [["service-clients"], ["ai-service"]];
  const create = useAction((n: string) => api<ServiceClientCreated>("/service-clients", { method: "POST", body: { name: n } }), {
    invalidate,
    onSuccess: (r) => {
      setName("");
      setCreated(r);
    },
  });
  const rotate = useAction((id: string) => api<ServiceClientCreated>(`/service-clients/${id}/rotate-key`, { method: "POST" }), {
    invalidate,
    onSuccess: setCreated,
  });
  const toggle = useAction(
    (c: ServiceClient) => api(`/service-clients/${c.id}/${c.is_active ? "deactivate" : "activate"}`, { method: "POST" }),
    { success: "Client updated", invalidate },
  );

  const statusColumns: Column<ProcessingStatus>[] = [
    { key: "name", header: "Engine", cell: (s) => <span className="font-medium">{s.name}</span> },
    {
      key: "state",
      header: "State",
      cell: (s) => (s.is_stale ? <StatusBadge value="OFFLINE" label="Not reporting" /> : <StatusBadge value={String(s.status?.state ?? "UNKNOWN")} />),
    },
    { key: "version", header: "Version", cell: (s) => String(s.status?.engine_version ?? "—"), hideOnMobile: true },
    {
      key: "cams",
      header: "Active cameras",
      cell: (s) => (Array.isArray(s.status?.active_cameras) ? s.status.active_cameras.length : "—"),
      hideOnMobile: true,
    },
    { key: "queue", header: "Queue", cell: (s) => String(s.status?.queue_depth ?? "—"), hideOnMobile: true },
    {
      key: "inf",
      header: "Inference",
      cell: (s) => (typeof s.status?.avg_inference_ms === "number" ? `${s.status.avg_inference_ms.toFixed(0)} ms` : "—"),
      hideOnMobile: true,
    },
    { key: "seen", header: "Last report", cell: (s) => (s.last_status_at ? fmtRelative(s.last_status_at) : "Never") },
  ];

  const clientColumns: Column<ServiceClient>[] = [
    { key: "name", header: "Client", cell: (c) => <span className="font-medium">{c.name}</span> },
    { key: "prefix", header: "Key prefix", cell: (c) => <code className="text-xs">{c.key_prefix}…</code> },
    { key: "seen", header: "Last seen", cell: (c) => (c.last_seen_at ? fmtRelative(c.last_seen_at) : "Never"), hideOnMobile: true },
    { key: "status", header: "Status", cell: (c) => <StatusBadge value={c.is_active ? "ACTIVE" : "INACTIVE"} /> },
    {
      key: "actions",
      header: <span className="sr-only">Actions</span>,
      className: "text-right",
      cell: (c) => (
        <div className="flex justify-end gap-1">
          <ConfirmDialog
            trigger={<Button variant="ghost" size="sm">Rotate key</Button>}
            title={`Rotate the key for ${c.name}?`}
            description="The current key stops working immediately. Update the AI engine with the new key."
            confirmLabel="Rotate"
            destructive
            onConfirm={() => rotate.mutate(c.id)}
          />
          <ConfirmDialog
            trigger={<Button variant="ghost" size="sm">{c.is_active ? "Deactivate" : "Activate"}</Button>}
            title={c.is_active ? `Deactivate ${c.name}?` : `Activate ${c.name}?`}
            description={c.is_active ? "The engine can no longer submit events or heartbeats." : "The engine can submit events again."}
            confirmLabel={c.is_active ? "Deactivate" : "Activate"}
            destructive={c.is_active}
            onConfirm={() => toggle.mutate(c)}
          />
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-4">
      <Section title="Processing status" description="As last reported by each AI engine to the backend">
        <DataTable
          columns={statusColumns}
          rows={status.data}
          rowKey={(s) => s.service_client_id}
          isPending={status.isPending}
          error={status.error}
          onRetry={() => status.refetch()}
          empty="No AI engine has reported yet"
        />
      </Section>
      {manage && (
        <Section title="Service clients" description="Machine credentials used by AI engines to call the backend">
          <form
            className="flex flex-wrap items-end gap-2 border-b p-4"
            onSubmit={(e) => {
              e.preventDefault();
              if (name.trim()) create.mutate(name.trim());
            }}
          >
            <Input placeholder="Client name, e.g. engine-gate-1" value={name} onChange={(e) => setName(e.target.value)} maxLength={100} className="max-w-xs" aria-label="Client name" />
            <Button type="submit" disabled={!name.trim() || create.isPending}>
              {create.isPending ? <Loader2 className="animate-spin" /> : <Plus />} Create client
            </Button>
          </form>
          <DataTable
            columns={clientColumns}
            rows={clients.data}
            rowKey={(c) => c.id}
            isPending={clients.isPending}
            error={clients.error}
            onRetry={() => clients.refetch()}
          />
        </Section>
      )}
      {created && <KeyReveal created={created} onClose={() => setCreated(null)} />}
    </div>
  );
}
