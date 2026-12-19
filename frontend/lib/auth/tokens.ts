/**
 * Token storage shared by all tabs.
 *
 * The access token is short-lived; the refresh token is single-use and rotated by the backend on every
 * refresh. Refreshes are serialised across tabs with the Web Locks API so two tabs never spend the same
 * refresh token (which the backend would reject).
 */
import { API_URL } from "@/lib/config";
import type { TokenResponse } from "@/lib/api/types";

const KEY = "cctv.auth";

type Stored = { access: string; refresh: string; accessExpiresAt: number };

function read(): Stored | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Stored) : null;
  } catch {
    return null;
  }
}

export function storeTokens(t: TokenResponse): void {
  const value: Stored = {
    access: t.access_token,
    refresh: t.refresh_token,
    // refresh 30 s before the real expiry
    accessExpiresAt: Date.now() + (t.expires_in - 30) * 1000,
  };
  window.localStorage.setItem(KEY, JSON.stringify(value));
}

export function clearTokens(): void {
  window.localStorage.removeItem(KEY);
}

export function hasSession(): boolean {
  return read() !== null;
}

export function getRefreshToken(): string | null {
  return read()?.refresh ?? null;
}

async function withLock<T>(fn: () => Promise<T>): Promise<T> {
  if (typeof navigator !== "undefined" && navigator.locks) {
    return navigator.locks.request("cctv-auth-refresh", fn);
  }
  return fn();
}

let inFlight: Promise<string | null> | null = null;

/** Returns a valid access token, refreshing it when needed. Null means the session is over. */
export async function getAccessToken(forceRefresh = false): Promise<string | null> {
  const current = read();
  if (!current) return null;
  if (!forceRefresh && current.accessExpiresAt > Date.now()) return current.access;
  inFlight ??= withLock(async () => {
    const latest = read();
    if (!latest) return null;
    // another tab may already have refreshed while we waited for the lock
    if (latest.refresh !== current.refresh && latest.accessExpiresAt > Date.now()) return latest.access;
    const res = await fetch(`${API_URL}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: latest.refresh }),
    }).catch(() => null);
    if (!res) return latest.access; // network down: keep the session, the request will fail visibly
    if (!res.ok) {
      clearTokens();
      return null;
    }
    const tokens = (await res.json()) as TokenResponse;
    storeTokens(tokens);
    return tokens.access_token;
  }).finally(() => {
    inFlight = null;
  });
  return inFlight;
}
