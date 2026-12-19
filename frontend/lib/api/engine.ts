"use client";

/** Calls the AI engine through the authenticated Next.js proxy (/api/engine/*). */
import { useQuery } from "@tanstack/react-query";
import { getAccessToken } from "@/lib/auth/tokens";
import { ApiError } from "./client";

export type EngineCamera = {
  id: string;
  name: string;
  camera_type: string;
  config_version: number;
  zones: number;
  lines: number;
  running: boolean;
  paused: boolean;
  error: string | null;
  health: {
    status: "ONLINE" | "DEGRADED" | "OFFLINE";
    message: string | null;
    fps: number;
    latency_ms: number;
    frames_dropped: number;
    resolution: string | null;
    extra: Record<string, unknown>;
  } | null;
  capture: { connected: boolean; measured_fps: number; last_error: string | null; reconnects: number } | null;
};

export type EngineStatus = {
  engine: string;
  version: string;
  state: string;
  uptime_seconds: number;
  backend_online: boolean | null;
  inference_device: string | null;
  detector: string | null;
  face_recognition: boolean;
  enrolled_employees: number;
  cameras_running: number;
  avg_inference_ms: number | null;
  cpu_percent: number;
  memory_mb: number;
  queue: { pending: number; dead: number };
};

async function engineFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const token = await getAccessToken();
  const res = await fetch(`/api/engine/${path}`, {
    ...init,
    headers: { ...(init.headers ?? {}), Authorization: `Bearer ${token ?? ""}` },
    cache: "no-store",
  });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { error?: { code: string; message: string } } | null;
    throw new ApiError(res.status, body?.error?.code ?? "engine_error", body?.error?.message ?? `Engine request failed (${res.status})`);
  }
  return res;
}

export const engineJson = async <T>(path: string, init?: RequestInit) => (await engineFetch(path, init)).json() as Promise<T>;
export const engineBlob = async (path: string) => (await engineFetch(path)).blob();

export function useEngineCameras() {
  return useQuery({
    queryKey: ["engine", "cameras"],
    queryFn: () => engineJson<EngineCamera[]>("cameras"),
    refetchInterval: 5000,
    retry: false,
  });
}

export function useEngineStatus() {
  return useQuery({
    queryKey: ["engine", "status"],
    queryFn: () => engineJson<EngineStatus>("status"),
    refetchInterval: 10000,
    retry: false,
  });
}
