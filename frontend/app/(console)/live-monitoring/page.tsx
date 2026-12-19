"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { EventRow } from "@/components/common/event-row";
import { PageHeader, Section } from "@/components/common/page-header";
import { EmptyState, ErrorState, LoadingRows, QueryState } from "@/components/common/states";
import { StatusBadge } from "@/components/common/status-badge";
import { CameraPreview } from "@/features/cameras/camera-preview";
import { WebcamTest } from "@/features/cameras/webcam-test";
import { api, errorMessage } from "@/lib/api/client";
import { useEngineCameras, useEngineStatus } from "@/lib/api/engine";
import { useAllCameras } from "@/lib/api/queries";
import type { Camera, DetectionEvent, Page } from "@/lib/api/types";
import { RequirePermission } from "@/lib/auth/auth-gate";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { fmtRelative } from "@/lib/format";
import { useLiveFeed } from "@/lib/live/live-feed";
import { cn } from "@/lib/utils";

function EngineBar() {
  const status = useEngineStatus();
  if (status.isPending) return null;
  if (status.isError)
    return (
      <p className="rounded-md border bg-background px-3 py-2 text-xs text-muted-foreground">
        AI engine: <span className="text-brand">unavailable</span> · {errorMessage(status.error)}. Stream previews need the engine;
        detection history below still comes from the backend.
      </p>
    );
  const s = status.data;
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-1 rounded-md border bg-background px-3 py-2 text-xs text-muted-foreground">
      <span>
        AI engine <span className="font-medium text-foreground">{s.engine}</span>
      </span>
      <StatusBadge value={s.state === "RUNNING" ? "ONLINE" : "DEGRADED"} label={s.state} />
      <span>{s.cameras_running} cameras processing</span>
      <span>Device {s.inference_device ?? "—"}</span>
      <span>Inference {s.avg_inference_ms ? `${Math.round(s.avg_inference_ms)} ms` : "—"}</span>
      <span>Face recognition {s.face_recognition ? `on (${s.enrolled_employees} enrolled)` : "off"}</span>
      <span>Queue {s.queue.pending}</span>
    </div>
  );
}

function CameraEvents({ cameraId }: { cameraId: string }) {
  const query = useQuery({
    queryKey: ["events", "camera", cameraId],
    queryFn: () => api<Page<DetectionEvent>>("/events", { query: { camera_id: cameraId, page_size: 15 } }),
  });
  return (
    <QueryState query={query} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No detections from this camera yet" />}>
      {(d) => (
        <ul className="max-h-[420px] divide-y overflow-y-auto">
          {d.items.map((e) => (
            <EventRow key={e.id} event={e} />
          ))}
        </ul>
      )}
    </QueryState>
  );
}

function SelectedCamera({ camera, onClose }: { camera: Camera; onClose: () => void }) {
  const engine = useEngineCameras();
  const info = engine.data?.find((c) => c.id === camera.id);
  return (
    <div className="space-y-4">
      <Section
        title={camera.name}
        description={`${camera.zone?.name ?? "No zone"} · ${camera.location ?? "No location"}`}
        actions={
          <div className="flex gap-1">
            <Button variant="ghost" size="icon-sm" asChild aria-label="Open camera details">
              <Link href={`/cameras/${camera.id}`}>
                <ExternalLink />
              </Link>
            </Button>
            <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="Close panel">
              <X />
            </Button>
          </div>
        }
      >
        <div className="space-y-3 p-3">
          <CameraPreview cameraId={camera.id} enabled={camera.is_enabled} />
          <dl className="grid grid-cols-3 gap-2 text-xs">
            <div>
              <dt className="text-muted-foreground">Status</dt>
              <dd className="mt-0.5">
                <StatusBadge value={camera.connection_status} />
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Processing</dt>
              <dd className="mt-0.5 tabular">{info?.health ? `${info.health.fps} fps · ${Math.round(info.health.latency_ms)} ms` : "—"}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">People tracked</dt>
              <dd className="mt-0.5 tabular">{(info?.health?.extra?.active_tracks as number | undefined) ?? "—"}</dd>
            </div>
          </dl>
          {camera.last_status_message && camera.connection_status !== "ONLINE" && (
            <p role="alert" className="rounded-sm border border-brand/30 bg-brand/5 px-2 py-1.5 text-xs text-brand">
              {camera.last_status_message}
            </p>
          )}
        </div>
      </Section>
      <Section title="Recent detections" description="Unidentified people stay unassigned until reviewed">
        <CameraEvents cameraId={camera.id} />
      </Section>
    </div>
  );
}

function CameraGrid({ cameras, selected, onSelect }: { cameras: Camera[]; selected: string | null; onSelect: (id: string) => void }) {
  return (
    <div className={cn("grid gap-3", selected ? "sm:grid-cols-2" : "sm:grid-cols-2 xl:grid-cols-3")}>
      {cameras.map((c) => (
        <button
          key={c.id}
          type="button"
          onClick={() => onSelect(c.id)}
          aria-pressed={selected === c.id}
          className={cn(
            "overflow-hidden rounded-md border bg-card text-left transition-colors hover:border-foreground/30",
            selected === c.id && "border-foreground ring-1 ring-foreground",
          )}
        >
          <CameraPreview cameraId={c.id} enabled={c.is_enabled} intervalMs={2500} className="rounded-none" />
          <div className="flex items-center justify-between gap-2 px-3 py-2">
            <div className="min-w-0">
              <p className="truncate text-sm font-medium">{c.name}</p>
              <p className="truncate text-xs text-muted-foreground">
                {c.zone?.name ?? "No zone"} · {fmtRelative(c.last_heartbeat_at)}
              </p>
            </div>
            <StatusBadge value={c.connection_status} />
          </div>
        </button>
      ))}
    </div>
  );
}

function LiveFeedList() {
  const { lastEvents, status } = useLiveFeed();
  return (
    <Section title="Live detection feed" description={status === "live" ? "Real-time events from all cameras" : "Live updates are offline"}>
      {lastEvents.length === 0 ? (
        <EmptyState title="Waiting for detections" description="New events from the AI engine appear here as they arrive." />
      ) : (
        <ul className="max-h-[520px] divide-y overflow-y-auto">
          {lastEvents.map((e) => (
            <EventRow key={e.id} event={e} />
          ))}
        </ul>
      )}
    </Section>
  );
}

function LiveMonitoring() {
  const { can } = useAuth();
  const cameras = useAllCameras();
  const [selected, setSelected] = useState<string | null>(null);
  const enabled = useMemo(() => (cameras.data ?? []).filter((c) => c.is_enabled), [cameras.data]);
  const selectedCamera = enabled.find((c) => c.id === selected) ?? null;

  return (
    <>
      <PageHeader title="Live monitoring" description="Annotated camera streams from the AI engine. Video is never recorded." />
      <EngineBar />
      <Tabs defaultValue="cameras">
        <TabsList>
          <TabsTrigger value="cameras">Cameras</TabsTrigger>
          {can(P.EVENTS_READ) && <TabsTrigger value="feed">Live feed</TabsTrigger>}
          <TabsTrigger value="webcam">Webcam testing</TabsTrigger>
        </TabsList>
        <TabsContent value="cameras">
          {cameras.isPending ? (
            <LoadingRows rows={4} />
          ) : cameras.isError ? (
            <ErrorState error={cameras.error} onRetry={() => cameras.refetch()} />
          ) : enabled.length === 0 ? (
            <div className="rounded-md border bg-card">
              <EmptyState
                title="No enabled cameras"
                description="Add an IP camera or a development webcam in Cameras. Streams appear here once the AI engine connects."
                action={
                  can(P.CAMERAS_WRITE) && (
                    <Button size="sm" variant="outline" asChild>
                      <Link href="/cameras">Go to cameras</Link>
                    </Button>
                  )
                }
              />
            </div>
          ) : (
            <div className={cn("grid gap-4", selectedCamera && "lg:grid-cols-[1fr_420px]")}>
              <CameraGrid cameras={enabled} selected={selected} onSelect={setSelected} />
              {selectedCamera && <SelectedCamera camera={selectedCamera} onClose={() => setSelected(null)} />}
            </div>
          )}
        </TabsContent>
        <TabsContent value="feed">
          <LiveFeedList />
        </TabsContent>
        <TabsContent value="webcam">
          <WebcamTest />
        </TabsContent>
      </Tabs>
    </>
  );
}

export default function LiveMonitoringPage() {
  return (
    <RequirePermission perms={[P.CAMERAS_READ]}>
      <LiveMonitoring />
    </RequirePermission>
  );
}
