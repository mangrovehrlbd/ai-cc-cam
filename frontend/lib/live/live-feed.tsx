"use client";

/**
 * Backend live feed (/ws/dashboard). One connection per console session. Incoming messages
 * invalidate the matching TanStack Query caches, so every page shows fresh data without polling.
 */
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { getAccessToken } from "@/lib/auth/tokens";
import { WS_URL } from "@/lib/config";
import type { DetectionEvent } from "@/lib/api/types";

export type LiveStatus = "connecting" | "live" | "offline";
type LiveMessage = { type: string; timestamp: string; data: unknown };

const LiveContext = createContext<{ status: LiveStatus; lastEvents: DetectionEvent[] }>({
  status: "offline",
  lastEvents: [],
});

const INVALIDATE: Record<string, string[][]> = {
  "detection_event.created": [["events"], ["dashboard"]],
  "detection_event.reviewed": [["events"], ["dashboard"]],
  "alert.created": [["alerts"], ["dashboard"]],
  "alert.updated": [["alerts"], ["dashboard"]],
  "camera.status": [["cameras"], ["dashboard"]],
  "presence.changed": [["presence"], ["employees"], ["dashboard"]],
  "movement_session.updated": [["sessions"], ["dashboard"], ["timeline"]],
  "submission.updated": [["submissions"]],
};

export function LiveFeedProvider({ children }: { children: React.ReactNode }) {
  const qc = useQueryClient();
  const [status, setStatus] = useState<LiveStatus>("connecting");
  const [lastEvents, setLastEvents] = useState<DetectionEvent[]>([]);
  const pending = useRef(new Set<string>());

  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    let retry = 1000;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let ping: ReturnType<typeof setInterval> | undefined;
    let flush: ReturnType<typeof setTimeout> | undefined;

    const scheduleInvalidate = (keys: string[][]) => {
      keys.forEach((k) => pending.current.add(JSON.stringify(k)));
      // coalesce bursts of events into one refetch round
      flush ??= setTimeout(() => {
        pending.current.forEach((k) => qc.invalidateQueries({ queryKey: JSON.parse(k) }));
        pending.current.clear();
        flush = undefined;
      }, 500);
    };

    const connect = async () => {
      setStatus("connecting");
      const token = await getAccessToken();
      if (closed || !token) return;
      ws = new WebSocket(WS_URL);
      ws.onopen = () => ws?.send(JSON.stringify({ token })); // token in the first message, never the URL
      ws.onmessage = (e) => {
        if (e.data === "pong") return;
        let msg: LiveMessage;
        try {
          msg = JSON.parse(e.data);
        } catch {
          return;
        }
        if (msg.type === "connection.ready") {
          setStatus("live");
          retry = 1000;
          return;
        }
        if (msg.type === "detection_event.created") {
          setLastEvents((prev) => [msg.data as DetectionEvent, ...prev].slice(0, 50));
        }
        const keys = INVALIDATE[msg.type];
        if (keys) scheduleInvalidate(keys);
      };
      ws.onclose = () => {
        clearInterval(ping);
        if (closed) return;
        setStatus("offline");
        timer = setTimeout(connect, retry);
        retry = Math.min(retry * 2, 30000);
      };
      ping = setInterval(() => ws?.readyState === WebSocket.OPEN && ws.send("ping"), 25000);
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      clearTimeout(flush);
      clearInterval(ping);
      ws?.close();
    };
  }, [qc]);

  return <LiveContext.Provider value={{ status, lastEvents }}>{children}</LiveContext.Provider>;
}

export const useLiveFeed = () => useContext(LiveContext);
