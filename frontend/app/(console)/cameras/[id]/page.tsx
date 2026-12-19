"use client";

import Link from "next/link";
import { useLayoutEffect, useState } from "react";
import { useParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Pencil, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { Section } from "@/components/common/page-header";
import { ErrorState, LoadingRows } from "@/components/common/states";
import { StatusBadge } from "@/components/common/status-badge";
import { CameraForm, toPayload } from "@/features/cameras/camera-form";
import { CameraPreview } from "@/features/cameras/camera-preview";
import { streamSummary } from "@/features/cameras/stream";
import { api, errorMessage } from "@/lib/api/client";
import { useEngineCameras } from "@/lib/api/engine";
import type { Camera } from "@/lib/api/types";
import { RequirePermission } from "@/lib/auth/auth-gate";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";
import { fmtDateTime, fmtRelative, humanize } from "@/lib/format";
import { useAction } from "@/lib/hooks";

function Item({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 text-sm break-words">{children ?? "—"}</dd>
    </div>
  );
}

/** Live capture state reported by the AI engine for this camera (the connection test). */
function EngineConnection({ cameraId }: { cameraId: string }) {
  const engine = useEngineCameras();
  const cam = engine.data?.find((c) => c.id === cameraId);
  return (
    <Section
      title="Connection test"
      description="Live state reported by the AI engine"
      actions={
        <Button variant="outline" size="sm" onClick={() => engine.refetch()} disabled={engine.isFetching}>
          <RefreshCw className={engine.isFetching ? "animate-spin" : undefined} /> Check now
        </Button>
      }
    >
      <div className="p-4 text-sm">
        {engine.isPending ? (
          <p className="text-muted-foreground">Contacting AI engine…</p>
        ) : engine.isError ? (
          <p className="text-muted-foreground">AI engine unavailable: {errorMessage(engine.error)}</p>
        ) : !cam ? (
          <p className="text-muted-foreground">
            The AI engine has not loaded this camera yet. Enabled cameras are picked up within about 30 seconds.
          </p>
        ) : (
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Item label="Pipeline">{cam.running ? "Running" : cam.paused ? "Paused" : "Stopped"}</Item>
            <Item label="Stream">
              {cam.capture ? <StatusBadge value={cam.capture.connected ? "ONLINE" : "OFFLINE"} label={cam.capture.connected ? "Connected" : "Not connected"} /> : "—"}
            </Item>
            <Item label="Capture FPS">{cam.capture?.measured_fps ?? "—"}</Item>
            <Item label="Processed FPS">{cam.health?.fps ?? "—"}</Item>
            <Item label="Inference">{cam.health ? `${Math.round(cam.health.latency_ms)} ms` : "—"}</Item>
            <Item label="Reconnects">{cam.capture?.reconnects ?? "—"}</Item>
            <Item label="Zones / lines">{`${cam.zones} / ${cam.lines}`}</Item>
            <Item label="Error">{cam.error ?? cam.capture?.last_error ?? "None"}</Item>
          </dl>
        )}
      </div>
    </Section>
  );
}

/** Zone polygons and crossing lines (normalised coordinates), e.g. pasted from the engine's draw_regions tool. */
function GeometryEditor({ camera }: { camera: Camera }) {
  const { can } = useAuth();
  const initial = JSON.stringify({ zone_regions: camera.zone_regions, crossing_lines: camera.crossing_lines }, null, 2);
  const [text, setText] = useState(initial);
  const [parseError, setParseError] = useState<string | null>(null);
  const save = useAction(
    (body: unknown) => api<Camera>(`/cameras/${camera.id}`, { method: "PATCH", body }),
    { success: "Geometry saved; the AI engine reloads the camera at its next sync", invalidate: [["cameras"]] },
  );
  return (
    <Section
      title="Zones and crossing lines"
      description={`${camera.zone_regions.length} zone polygon(s), ${camera.crossing_lines.length} line(s) · config version ${camera.config_version}`}
    >
      <div className="space-y-2 p-4">
        <p className="text-xs text-muted-foreground">
          Coordinates are fractions of the image (0 to 1, top-left origin). Draw them on a live frame with{" "}
          <code className="text-foreground">python -m app.tools.draw_regions</code> on the AI engine and paste the output here.
        </p>
        <Textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={10}
          className="font-mono text-xs"
          readOnly={!can(P.CAMERAS_WRITE)}
          aria-label="Camera geometry JSON"
        />
        {parseError && <p className="text-xs text-brand">{parseError}</p>}
        {can(P.CAMERAS_WRITE) && (
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" onClick={() => setText(initial)} disabled={text === initial}>
              Reset
            </Button>
            <Button
              size="sm"
              disabled={text === initial || save.isPending}
              onClick={() => {
                try {
                  const parsed = JSON.parse(text);
                  setParseError(null);
                  save.mutate({ zone_regions: parsed.zone_regions ?? [], crossing_lines: parsed.crossing_lines ?? [] });
                } catch {
                  setParseError("Not valid JSON");
                }
              }}
            >
              Save geometry
            </Button>
          </div>
        )}
      </div>
    </Section>
  );
}

function CameraDetail({ id }: { id: string }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  useLayoutEffect(() => () => setEditing(false), []);
  const query = useQuery({ queryKey: ["cameras", id], queryFn: () => api<Camera>(`/cameras/${id}`) });
  const toggle = useAction((enable: boolean) => api(`/cameras/${id}/${enable ? "enable" : "disable"}`, { method: "POST" }), {
    success: "Camera updated",
    invalidate: [["cameras"]],
  });

  if (query.isPending) return <LoadingRows rows={6} />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  const c = query.data;
  const metrics = (c.health_metrics ?? {}) as Record<string, unknown>;

  return (
    <>
      <Button variant="ghost" size="sm" asChild className="-ml-2 w-fit">
        <Link href="/cameras">
          <ArrowLeft /> Cameras
        </Link>
      </Button>
      <div className="flex flex-col gap-3 border-b pb-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold">{c.name}</h1>
            {c.is_enabled ? <StatusBadge value={c.connection_status} /> : <StatusBadge value="INACTIVE" label="Disabled" />}
            {c.is_test_device && <StatusBadge value="NOT_REQUIRED" label="Test device" />}
          </div>
          <p className="mt-0.5 font-mono text-xs text-muted-foreground">{c.id}</p>
        </div>
        {can(P.CAMERAS_WRITE) && (
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
              <Pencil /> Edit
            </Button>
            <ConfirmDialog
              trigger={<Button variant={c.is_enabled ? "destructive" : "outline"} size="sm">{c.is_enabled ? "Disable" : "Enable"}</Button>}
              title={c.is_enabled ? "Disable camera?" : "Enable camera?"}
              description={c.is_enabled ? "The AI engine stops processing this camera. History is kept." : "The AI engine starts processing this camera again."}
              confirmLabel={c.is_enabled ? "Disable" : "Enable"}
              destructive={c.is_enabled}
              onConfirm={() => toggle.mutate(!c.is_enabled)}
            />
          </div>
        )}
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        <div className="space-y-4 lg:col-span-3">
          <Section title="Live preview" description="Annotated frames from the AI engine; nothing is recorded">
            <div className="p-3">
              <CameraPreview cameraId={c.id} enabled={c.is_enabled} />
            </div>
          </Section>
          <EngineConnection cameraId={c.id} />
        </div>
        <div className="space-y-4 lg:col-span-2">
          <Section title="Configuration">
            <dl className="grid grid-cols-2 gap-3 p-4">
              <Item label="Type">{humanize(c.camera_type)}</Item>
              <Item label="Zone">{c.zone?.name}</Item>
              <Item label="Direction">{humanize(c.direction)}</Item>
              <Item label="Location">{c.location}</Item>
              <div className="col-span-2">
                <Item label="Stream">
                  <span className="font-mono text-xs">{streamSummary(c)}</span>
                </Item>
              </div>
              <Item label="Processing FPS">{(c.processing_config as Record<string, unknown>)?.fps as number | undefined}</Item>
              <Item label="ONVIF">{c.onvif_supported ? "Supported" : "No"}</Item>
            </dl>
          </Section>
          <Section title="Health">
            <dl className="grid grid-cols-2 gap-3 p-4">
              <Item label="Last heartbeat">{fmtRelative(c.last_heartbeat_at)}</Item>
              <Item label="Status changed">{fmtDateTime(c.last_status_change_at)}</Item>
              <Item label="Resolution">{metrics.resolution as string | undefined}</Item>
              <Item label="FPS">{metrics.fps as number | undefined}</Item>
              <Item label="Latency">{metrics.latency_ms !== undefined && metrics.latency_ms !== null ? `${Math.round(metrics.latency_ms as number)} ms` : null}</Item>
              <Item label="Dropped frames">{metrics.frames_dropped as number | undefined}</Item>
              <div className="col-span-2">
                <Item label="Last message">{c.last_status_message}</Item>
              </div>
            </dl>
          </Section>
        </div>
      </div>
      <GeometryEditor key={c.config_version} camera={c} />

      <Dialog open={editing} onOpenChange={setEditing}>
        <DialogContent className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>Edit camera</DialogTitle>
            <DialogDescription>Stream changes take effect on the AI engine within about 30 seconds.</DialogDescription>
          </DialogHeader>
          {editing && (
            <CameraForm
              initial={c}
              submitLabel="Save changes"
              onCancel={() => setEditing(false)}
              onSubmit={async (v) => {
                try {
                  await api<Camera>(`/cameras/${c.id}`, { method: "PATCH", body: toPayload(v, c) });
                  qc.invalidateQueries({ queryKey: ["cameras"] });
                  toast.success("Camera updated");
                  setEditing(false);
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

export default function CameraPage() {
  const { id } = useParams<{ id: string }>();
  return (
    <RequirePermission perms={[P.CAMERAS_READ]}>
      <CameraDetail id={id} />
    </RequirePermission>
  );
}
