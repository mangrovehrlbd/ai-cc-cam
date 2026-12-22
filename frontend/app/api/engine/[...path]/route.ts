/**
 * Server-side proxy to the AI engine's local control API.
 *
 * The engine's control key (AI_ENGINE_CONTROL_KEY) stays on the server and never reaches the browser.
 * Every request is authorised against the backend: the caller's JWT must be valid and carry the
 * permission required for the path. Only an explicit allowlist of read-mostly paths is forwarded.
 */
import { createHash } from "node:crypto";

const ENGINE_URL = (process.env.AI_ENGINE_URL ?? "").replace(/\/+$/, "");
const ENGINE_KEY = process.env.AI_ENGINE_CONTROL_KEY ?? "";
const API_URL = (process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1").replace(/\/+$/, "");

const UUID = "[0-9a-fA-F-]{36}";
const RULES: { method: "GET" | "POST"; pattern: RegExp; perm: string }[] = [
  { method: "GET", pattern: /^status$/, perm: "cameras:read" },
  { method: "GET", pattern: /^cameras$/, perm: "cameras:read" },
  { method: "GET", pattern: new RegExp(`^cameras/${UUID}/preview\\.jpg$`), perm: "cameras:read" },
  { method: "GET", pattern: /^events\/recent$/, perm: "events:read" },
  { method: "POST", pattern: new RegExp(`^cameras/${UUID}/test-event$`), perm: "cameras:write" },
  // Face enrolment: multipart images, forwarded in memory only (never logged or stored here).
  { method: "POST", pattern: new RegExp(`^enrollments/${UUID}$`), perm: "biometrics:manage" },
];

const MAX_ENROLL_BODY_BYTES = 40 * 1024 * 1024;

// Short cache of validated tokens so 1-2 preview frames per second do not hit /auth/me every time.
const tokenCache = new Map<string, { perms: Set<string>; until: number }>();

function error(status: number, code: string, message: string) {
  return Response.json({ error: { code, message } }, { status, headers: { "Cache-Control": "no-store" } });
}

async function permissionsFor(authorization: string | null): Promise<Set<string> | null> {
  if (!authorization?.startsWith("Bearer ")) return null;
  const key = createHash("sha256").update(authorization).digest("hex");
  const cached = tokenCache.get(key);
  if (cached && cached.until > Date.now()) return cached.perms;
  const res = await fetch(`${API_URL}/auth/me`, { headers: { Authorization: authorization }, cache: "no-store" }).catch(() => null);
  if (!res?.ok) return null;
  const me = (await res.json()) as { permissions: string[]; is_active: boolean };
  if (!me.is_active) return null;
  const perms = new Set(me.permissions);
  if (tokenCache.size > 500) tokenCache.clear();
  tokenCache.set(key, { perms, until: Date.now() + 30_000 });
  return perms;
}

async function handle(request: Request, ctx: RouteContext<"/api/engine/[...path]">) {
  const { path } = await ctx.params;
  const joined = path.join("/");
  const method = request.method as "GET" | "POST";
  const rule = RULES.find((r) => r.method === method && r.pattern.test(joined));
  if (!rule) return error(404, "not_found", "Unknown engine endpoint");

  const perms = await permissionsFor(request.headers.get("authorization"));
  if (!perms) return error(401, "unauthorized", "Sign in again");
  if (!perms.has(rule.perm)) return error(403, "forbidden", "Missing permission");
  if (!ENGINE_URL || !ENGINE_KEY) {
    return error(503, "engine_not_configured", "AI engine connection is not configured (AI_ENGINE_URL / AI_ENGINE_CONTROL_KEY)");
  }

  const isEnroll = joined.startsWith("enrollments/");
  const contentType = request.headers.get("content-type") ?? "";
  let payload: BodyInit | undefined;
  if (method === "POST") {
    if (isEnroll) {
      if (!contentType.startsWith("multipart/form-data")) {
        return error(415, "unsupported_media_type", "Send the images as multipart form data");
      }
      if (Number(request.headers.get("content-length") ?? "0") > MAX_ENROLL_BODY_BYTES) {
        return error(413, "too_large", "Images are too large");
      }
      const buf = await request.arrayBuffer();
      if (buf.byteLength > MAX_ENROLL_BODY_BYTES) return error(413, "too_large", "Images are too large");
      payload = buf;
    } else {
      payload = await request.text();
    }
  }

  const search = new URL(request.url).search;
  let upstream: Response;
  try {
    upstream = await fetch(`${ENGINE_URL}/${joined}${search}`, {
      method,
      headers: {
        "X-Control-Key": ENGINE_KEY,
        ...(method === "POST" ? { "Content-Type": isEnroll ? contentType : "application/json" } : {}),
      },
      body: payload,
      cache: "no-store",
      signal: AbortSignal.timeout(isEnroll ? 60_000 : 5000),
    });
  } catch {
    return error(502, "engine_unavailable", "The AI engine is not reachable");
  }
  if (!upstream.ok) {
    const detail = await upstream.json().catch(() => null);
    const message = (detail as { detail?: string } | null)?.detail ?? `AI engine returned ${upstream.status}`;
    return error(upstream.status === 401 ? 502 : upstream.status, "engine_error", message);
  }
  return new Response(upstream.body, {
    status: upstream.status,
    headers: {
      "Content-Type": upstream.headers.get("Content-Type") ?? "application/json",
      "Cache-Control": "no-store",
    },
  });
}

export const GET = handle;
export const POST = handle;
