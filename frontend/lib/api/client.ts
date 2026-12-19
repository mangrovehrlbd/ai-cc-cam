/** Centralised API client: base URL, JWT, refresh-on-401, uniform errors, downloads. */
import { API_URL } from "@/lib/config";
import { getAccessToken } from "@/lib/auth/tokens";
import type { ApiErrorBody } from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: unknown,
    public requestId?: string,
  ) {
    super(message);
  }
}

/** Called when the session can no longer be refreshed (set by AuthProvider). */
let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

type Query = Record<string, string | number | boolean | null | undefined | (string | number)[]>;

export function buildUrl(path: string, query?: Query): string {
  const url = new URL(`${API_URL}${path}`);
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => url.searchParams.append(k, String(x)));
    else url.searchParams.set(k, String(v));
  }
  return url.toString();
}

type Options = {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  query?: Query;
  body?: unknown;
  form?: FormData;
  auth?: boolean;
  signal?: AbortSignal;
};

async function send(path: string, opts: Options, retried = false): Promise<Response> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (opts.auth !== false) {
    const token = await getAccessToken(retried);
    if (!token) {
      onUnauthorized();
      throw new ApiError(401, "unauthorized", "Your session has ended. Please sign in again.");
    }
    headers.Authorization = `Bearer ${token}`;
  }
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  try {
    res = await fetch(buildUrl(path, opts.query), { method: opts.method ?? "GET", headers, body, signal: opts.signal });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "network_error", "Cannot reach the server. Check your connection.");
  }
  if (res.status === 401 && opts.auth !== false && !retried) return send(path, opts, true);
  if (!res.ok) {
    let err: ApiErrorBody["error"] | undefined;
    try {
      err = ((await res.json()) as ApiErrorBody).error;
    } catch {
      /* non-JSON error */
    }
    if (res.status === 401 && opts.auth !== false) onUnauthorized();
    throw new ApiError(
      res.status,
      err?.code ?? "http_error",
      err?.message ?? `Request failed (${res.status})`,
      err?.details,
      err?.request_id,
    );
  }
  return res;
}

export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  const res = await send(path, opts);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

/** Fetch a binary resource (photo, export) with authentication. */
export async function apiBlob(path: string, query?: Query): Promise<{ blob: Blob; filename?: string }> {
  const res = await send(path, { query });
  const disposition = res.headers.get("Content-Disposition") ?? "";
  const filename = /filename="?([^";]+)"?/.exec(disposition)?.[1];
  return { blob: await res.blob(), filename };
}

export async function downloadFile(path: string, query: Query, fallbackName: string) {
  const { blob, filename } = await apiBlob(path, query);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename ?? fallbackName;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Human-readable message for any thrown value (includes field errors from 422 responses). */
export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    const details = e.details as { field?: string; loc?: unknown[]; message?: string; msg?: string }[] | undefined;
    if (Array.isArray(details) && details.length) {
      const first = details[0];
      const field = first.field ?? (Array.isArray(first.loc) ? first.loc.slice(-1)[0] : undefined);
      const msg = first.message ?? first.msg;
      if (msg) return field ? `${e.message}: ${field} - ${msg}` : `${e.message}: ${msg}`;
    }
    return e.message;
  }
  return e instanceof Error ? e.message : "Something went wrong";
}
