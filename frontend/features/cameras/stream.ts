import type { Camera } from "@/lib/api/types";

/** Masked, display-safe description of a camera's stream configuration. */
export function streamSummary(c: Camera): string {
  if (c.camera_type === "IP_CAMERA") {
    if (!c.rtsp_host) return "Not configured";
    return `rtsp://${c.rtsp_username ? `${c.rtsp_username}:${c.has_rtsp_password ? "••••" : ""}@` : ""}${c.rtsp_host}${c.rtsp_port ? `:${c.rtsp_port}` : ""}${c.rtsp_path ?? ""}`;
  }
  return c.source_identifier ? `Device ${c.source_identifier}` : "Not configured";
}
