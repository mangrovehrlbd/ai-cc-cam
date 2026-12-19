"use client";

import { useLayoutEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DataTable, Pagination, type Column } from "@/components/common/data-table";
import { FilterBar, FilterItem, SimpleSelect, enumOptions } from "@/components/common/form-controls";
import { PageHeader } from "@/components/common/page-header";
import { StatusBadge } from "@/components/common/status-badge";
import { CameraForm, toPayload } from "@/features/cameras/camera-form";
import { streamSummary } from "@/features/cameras/stream";
import { api, errorMessage } from "@/lib/api/client";
import { useZones } from "@/lib/api/queries";
import type { Camera, Page } from "@/lib/api/types";
import { RequirePermission } from "@/lib/auth/auth-gate";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { fmtRelative, humanize } from "@/lib/format";


const columns: Column<Camera>[] = [
  {
    key: "name",
    header: "Camera",
    cell: (c) => (
      <div className="min-w-0">
        <p className="truncate font-medium">
          {c.name}
          {c.is_test_device && <span className="ml-2 rounded-sm border px-1 text-[10px] uppercase text-muted-foreground">Test</span>}
        </p>
        <p className="font-mono text-[11px] text-muted-foreground">{c.id.slice(0, 8)}</p>
      </div>
    ),
  },
  { key: "type", header: "Type", cell: (c) => humanize(c.camera_type), hideOnMobile: true },
  { key: "zone", header: "Zone", cell: (c) => c.zone?.name ?? "—" },
  {
    key: "status",
    header: "Connection",
    cell: (c) => (c.is_enabled ? <StatusBadge value={c.connection_status} /> : <StatusBadge value="INACTIVE" label="Disabled" />),
  },
  { key: "last", header: "Last active", cell: (c) => fmtRelative(c.last_heartbeat_at), hideOnMobile: true },
  {
    key: "res",
    header: "Resolution",
    cell: (c) => ((c.health_metrics as Record<string, unknown> | null)?.resolution as string) ?? "—",
    hideOnMobile: true,
  },
  {
    key: "stream",
    header: "Stream",
    cell: (c) => <span className="block max-w-56 truncate font-mono text-xs text-muted-foreground">{streamSummary(c)}</span>,
    hideOnMobile: true,
  },
];

function CamerasView() {
  const router = useRouter();
  const { can } = useAuth();
  const qc = useQueryClient();
  const zones = useZones();
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const [zone, setZone] = useState("");
  const [page, setPage] = useState(1);
  const [adding, setAdding] = useState(false);
  useLayoutEffect(() => () => setAdding(false), []);

  const query = useQuery({
    queryKey: ["cameras", "list", { type, status, zone, page }],
    queryFn: () =>
      api<Page<Camera>>("/cameras", {
        query: { camera_type: type, connection_status: status, zone_id: zone, page, page_size: 25 },
      }),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <PageHeader
        title="Cameras"
        description="IP cameras and development webcams. Credentials are stored encrypted and never displayed."
        actions={
          can(P.CAMERAS_WRITE) && (
            <Button onClick={() => setAdding(true)}>
              <Plus /> Add camera
            </Button>
          )
        }
      />
      <div className="rounded-md border bg-card">
        <FilterBar>
          <FilterItem label="Type">
            <SimpleSelect value={type} onChange={(v) => (setType(v), setPage(1))} allLabel="All types" options={enumOptions(["IP_CAMERA", "WEBCAM", "OTHER"])} />
          </FilterItem>
          <FilterItem label="Connection">
            <SimpleSelect
              value={status}
              onChange={(v) => (setStatus(v), setPage(1))}
              allLabel="Any status"
              options={enumOptions(["ONLINE", "DEGRADED", "OFFLINE", "UNKNOWN"])}
            />
          </FilterItem>
          <FilterItem label="Zone">
            <SimpleSelect
              value={zone}
              onChange={(v) => (setZone(v), setPage(1))}
              allLabel="All zones"
              options={(zones.data ?? []).map((z) => ({ value: z.id, label: z.name }))}
            />
          </FilterItem>
        </FilterBar>
        <DataTable
          columns={columns}
          rows={query.data?.items}
          rowKey={(c) => c.id}
          isPending={query.isPending}
          error={query.error}
          onRetry={() => query.refetch()}
          onRowClick={(c) => router.push(`/cameras/${c.id}`)}
        />
        {query.data && <Pagination page={query.data.page} pages={query.data.pages} total={query.data.total} onPage={setPage} />}
      </div>
      <Dialog open={adding} onOpenChange={setAdding}>
        <DialogContent className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>Add camera</DialogTitle>
            <DialogDescription>The AI engine picks up new cameras at its next configuration sync (about 30 seconds).</DialogDescription>
          </DialogHeader>
          {adding && (
            <CameraForm
              submitLabel="Add camera"
              onCancel={() => setAdding(false)}
              onSubmit={async (v) => {
                try {
                  const cam = await api<Camera>("/cameras", { method: "POST", body: toPayload(v) });
                  qc.invalidateQueries({ queryKey: ["cameras"] });
                  toast.success(`${cam.name} added`);
                  setAdding(false);
                  router.push(`/cameras/${cam.id}`);
                } catch (e) {
                  toast.error(errorMessage(e));
                  throw e;
                }
              }}
            />
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}

export default function CamerasPage() {
  return (
    <RequirePermission perms={[P.CAMERAS_READ]}>
      <CamerasView />
    </RequirePermission>
  );
}
