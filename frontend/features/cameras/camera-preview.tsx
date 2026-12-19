"use client";

import { useEffect, useState } from "react";
import { CameraOff, VideoOff } from "lucide-react";
import { engineBlob } from "@/lib/api/engine";
import { errorMessage } from "@/lib/api/client";

/**
 * Live annotated preview from the AI engine, refreshed about once per second through the
 * authenticated proxy. Nothing is recorded. Shows a clear placeholder when no stream is available.
 */
export function CameraPreview({
  cameraId,
  enabled = true,
  intervalMs = 1000,
  className,
}: {
  cameraId: string;
  enabled?: boolean;
  intervalMs?: number;
  className?: string;
}) {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let stopped = false;
    let current: string | null = null;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const blob = await engineBlob(`cameras/${cameraId}/preview.jpg`);
        if (stopped) return;
        const next = URL.createObjectURL(blob);
        if (current) URL.revokeObjectURL(current);
        current = next;
        setUrl(next);
        setError(null);
      } catch (e) {
        if (!stopped) setError(errorMessage(e));
      }
      if (!stopped) timer = setTimeout(tick, intervalMs);
    };
    tick();
    return () => {
      stopped = true;
      clearTimeout(timer);
      if (current) URL.revokeObjectURL(current);
      setUrl(null);
    };
  }, [cameraId, enabled, intervalMs]);

  return (
    <div className={`relative aspect-video overflow-hidden rounded-sm bg-neutral-900 ${className ?? ""}`}>
      {enabled && url && !error ? (
        // eslint-disable-next-line @next/next/no-img-element -- live blob frames
        <img src={url} alt="Live camera preview" className="size-full object-contain" />
      ) : (
        <div className="flex size-full flex-col items-center justify-center gap-2 p-4 text-center text-neutral-400">
          {enabled ? <VideoOff className="size-6" /> : <CameraOff className="size-6" />}
          <p className="text-xs">
            {!enabled ? "Camera disabled" : error ? "No stream available" : "Connecting to stream…"}
          </p>
          {enabled && error && <p className="max-w-xs text-[11px] text-neutral-500">{error}</p>}
        </div>
      )}
    </div>
  );
}
