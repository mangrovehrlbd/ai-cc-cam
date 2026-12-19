"use client";

import { Controller, useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2, Lock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Field, SimpleSelect, enumOptions } from "@/components/common/form-controls";
import { useZones } from "@/lib/api/queries";
import type { Camera, CameraCreate } from "@/lib/api/types";

const schema = z
  .object({
    name: z.string().trim().min(1, "Name is required").max(120),
    camera_type: z.enum(["IP_CAMERA", "WEBCAM", "OTHER"]),
    location: z.string().max(255),
    zone_id: z.string(),
    direction: z.enum(["ENTRY", "EXIT", "BIDIRECTIONAL", "NONE"]),
    source_identifier: z.string().max(255),
    rtsp_host: z.string().max(255).refine((v) => v === "" || /^[A-Za-z0-9.\-:[\]]+$/.test(v), "Host name or IP address only"),
    rtsp_port: z.string().refine((v) => v === "" || (/^\d+$/.test(v) && +v >= 1 && +v <= 65535), "Port 1-65535"),
    rtsp_path: z.string().max(500),
    rtsp_username: z.string().max(120),
    rtsp_password: z.string().max(255),
    fps: z.string().refine((v) => v === "" || (+v > 0 && +v <= 30), "1-30 frames per second"),
    is_enabled: z.boolean(),
    is_test_device: z.boolean(),
  })
  .superRefine((v, ctx) => {
    if (v.camera_type === "IP_CAMERA" && !v.rtsp_host)
      ctx.addIssue({ code: "custom", path: ["rtsp_host"], message: "RTSP host is required for IP cameras" });
    if (v.camera_type === "WEBCAM" && !v.source_identifier)
      ctx.addIssue({ code: "custom", path: ["source_identifier"], message: "Device index is required, e.g. 0" });
  });
export type CameraValues = z.infer<typeof schema>;

function defaults(c?: Camera): CameraValues {
  return {
    name: c?.name ?? "",
    camera_type: c?.camera_type ?? "IP_CAMERA",
    location: c?.location ?? "",
    zone_id: c?.zone_id ?? "",
    direction: c?.direction ?? "NONE",
    source_identifier: c?.source_identifier ?? "",
    rtsp_host: c?.rtsp_host ?? "",
    rtsp_port: c?.rtsp_port ? String(c.rtsp_port) : "",
    rtsp_path: c?.rtsp_path ?? "",
    rtsp_username: c?.rtsp_username ?? "",
    rtsp_password: "",
    fps: c?.processing_config?.fps ? String(c.processing_config.fps) : "",
    is_enabled: c?.is_enabled ?? true,
    is_test_device: c?.is_test_device ?? false,
  };
}

/** Converts form values to the backend payload. An empty password field keeps the stored password. */
export function toPayload(v: CameraValues, existing?: Camera): CameraCreate {
  const ip = v.camera_type === "IP_CAMERA";
  const payload: CameraCreate = {
    name: v.name,
    camera_type: v.camera_type,
    location: v.location || null,
    zone_id: v.zone_id || null,
    direction: v.direction,
    source_identifier: v.source_identifier || null,
    rtsp_host: ip ? v.rtsp_host || null : null,
    rtsp_port: ip && v.rtsp_port ? Number(v.rtsp_port) : null,
    rtsp_path: ip ? v.rtsp_path || null : null,
    rtsp_username: ip ? v.rtsp_username || null : null,
    processing_config: { ...(existing?.processing_config ?? {}), ...(v.fps ? { fps: Number(v.fps) } : {}) },
    is_enabled: v.is_enabled,
    is_test_device: v.is_test_device,
  };
  if (ip && v.rtsp_password) payload.rtsp_password = v.rtsp_password;
  return payload;
}

export function CameraForm({
  initial,
  onSubmit,
  onCancel,
  submitLabel,
}: {
  initial?: Camera;
  onSubmit: (values: CameraValues) => Promise<unknown>;
  onCancel: () => void;
  submitLabel: string;
}) {
  const zones = useZones();
  const form = useForm<CameraValues>({ resolver: zodResolver(schema), defaultValues: defaults(initial) });
  const type = useWatch({ control: form.control, name: "camera_type" });
  const { errors, isSubmitting } = form.formState;
  const reg = form.register;

  return (
    <form onSubmit={form.handleSubmit((v) => onSubmit(v).catch(() => undefined))} className="grid gap-4 sm:grid-cols-2" noValidate>
      <Field label="Name" required error={errors.name?.message}>
        {(id) => <Input id={id} aria-invalid={!!errors.name} {...reg("name")} />}
      </Field>
      <Field label="Type" required>
        {(id) => (
          <Controller
            control={form.control}
            name="camera_type"
            render={({ field }) => (
              <SimpleSelect
                id={id}
                value={field.value}
                onChange={field.onChange}
                options={[
                  { value: "IP_CAMERA", label: "IP camera (RTSP)" },
                  { value: "WEBCAM", label: "Webcam / USB (testing)" },
                  { value: "OTHER", label: "Other" },
                ]}
              />
            )}
          />
        )}
      </Field>
      <Field label="Assigned zone">
        {(id) => (
          <Controller
            control={form.control}
            name="zone_id"
            render={({ field }) => (
              <SimpleSelect
                id={id}
                value={field.value}
                onChange={field.onChange}
                noneLabel="No zone"
                options={(zones.data ?? []).map((z) => ({ value: z.id, label: z.name }))}
              />
            )}
          />
        )}
      </Field>
      <Field label="Direction" hint="What crossing the camera's view means">
        {(id) => (
          <Controller
            control={form.control}
            name="direction"
            render={({ field }) => (
              <SimpleSelect id={id} value={field.value} onChange={field.onChange} options={enumOptions(["ENTRY", "EXIT", "BIDIRECTIONAL", "NONE"])} />
            )}
          />
        )}
      </Field>
      <Field label="Location" className="sm:col-span-2">
        {(id) => <Input id={id} placeholder="e.g. Ground floor, main entrance" {...reg("location")} />}
      </Field>

      {type === "IP_CAMERA" ? (
        <fieldset className="grid gap-4 rounded-md border p-3 sm:col-span-2 sm:grid-cols-2">
          <legend className="px-1 text-xs font-medium text-muted-foreground">RTSP stream</legend>
          <Field label="Host / IP" required error={errors.rtsp_host?.message}>
            {(id) => <Input id={id} placeholder="192.168.1.64" aria-invalid={!!errors.rtsp_host} {...reg("rtsp_host")} />}
          </Field>
          <Field label="Port" error={errors.rtsp_port?.message}>
            {(id) => <Input id={id} inputMode="numeric" placeholder="554" {...reg("rtsp_port")} />}
          </Field>
          <Field label="Stream path" className="sm:col-span-2">
            {(id) => <Input id={id} placeholder="/Streaming/Channels/102" {...reg("rtsp_path")} />}
          </Field>
          <Field label="Username">{(id) => <Input id={id} autoComplete="off" {...reg("rtsp_username")} />}</Field>
          <Field
            label="Password"
            hint={initial?.has_rtsp_password ? "A password is stored. Leave blank to keep it." : "Stored encrypted; never shown again."}
          >
            {(id, d) => (
              <div className="relative">
                <Lock className="absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
                <Input id={id} type="password" autoComplete="new-password" className="pl-8" aria-describedby={d} {...reg("rtsp_password")} />
              </div>
            )}
          </Field>
        </fieldset>
      ) : (
        <Field
          label={type === "WEBCAM" ? "Device index" : "Source identifier"}
          required={type === "WEBCAM"}
          error={errors.source_identifier?.message}
          hint={type === "WEBCAM" ? "0 for the first webcam on the AI engine machine" : undefined}
        >
          {(id, d) => <Input id={id} aria-describedby={d} {...reg("source_identifier")} />}
        </Field>
      )}

      <Field label="Processing rate (FPS)" error={errors.fps?.message} hint="Default comes from the AI engine (usually 8)">
        {(id, d) => <Input id={id} inputMode="numeric" aria-describedby={d} {...reg("fps")} />}
      </Field>
      <div className="flex flex-wrap items-center gap-6 sm:col-span-2">
        <Controller
          control={form.control}
          name="is_enabled"
          render={({ field }) => (
            <label className="flex items-center gap-2 text-sm">
              <Switch checked={field.value} onCheckedChange={field.onChange} /> Enabled
            </label>
          )}
        />
        <Controller
          control={form.control}
          name="is_test_device"
          render={({ field }) => (
            <label className="flex items-center gap-2 text-sm">
              <Switch checked={field.value} onCheckedChange={field.onChange} /> Development / test device
            </label>
          )}
        />
      </div>
      <div className="flex justify-end gap-2 sm:col-span-2">
        <Button type="button" variant="outline" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" disabled={isSubmitting}>
          {isSubmitting && <Loader2 className="animate-spin" />} {submitLabel}
        </Button>
      </div>
    </form>
  );
}
