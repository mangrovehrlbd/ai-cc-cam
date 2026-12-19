"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { api, setUnauthorizedHandler } from "@/lib/api/client";
import type { CurrentUser, TokenResponse } from "@/lib/api/types";
import { API_URL } from "@/lib/config";
import { clearTokens, getAccessToken, getRefreshToken, hasSession, storeTokens } from "./tokens";
import { CONSOLE_PERMISSION, type Permission } from "./permissions";

type AuthState = {
  user: CurrentUser | null;
  status: "loading" | "authenticated" | "anonymous";
  login: (email: string, password: string) => Promise<CurrentUser>;
  logout: () => Promise<void>;
  can: (...perms: Permission[]) => boolean;
  isConsoleUser: boolean;
  refreshUser: () => Promise<void>;
};

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [status, setStatus] = useState<AuthState["status"]>("loading");
  const queryClient = useQueryClient();
  const router = useRouter();

  const endSession = useCallback(() => {
    clearTokens();
    queryClient.clear();
    setUser(null);
    setStatus("anonymous");
  }, [queryClient]);

  const refreshUser = useCallback(async () => {
    const me = await api<CurrentUser>("/auth/me");
    setUser(me);
    setStatus("authenticated");
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      endSession();
      router.replace("/login");
    });
  }, [endSession, router]);

  useEffect(() => {
    if (status !== "loading") return;
    // Resolved asynchronously: the session lives in browser storage, unknown during prerendering.
    const me = hasSession() ? api<CurrentUser>("/auth/me") : Promise.reject(new Error("no session"));
    me.then(
      (u) => {
        setUser(u);
        setStatus("authenticated");
      },
      () => endSession(),
    );
  }, [status, endSession]);

  // Logging out in one tab logs out every tab.
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === "cctv.auth" && e.newValue === null) {
        endSession();
        router.replace("/login");
      }
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [endSession, router]);

  const login = useCallback(
    async (email: string, password: string) => {
      const tokens = await api<TokenResponse>("/auth/login", { method: "POST", body: { email, password }, auth: false });
      storeTokens(tokens);
      const me = await api<CurrentUser>("/auth/me");
      queryClient.clear();
      setUser(me);
      setStatus("authenticated");
      return me;
    },
    [queryClient],
  );

  const logout = useCallback(async () => {
    const refresh = getRefreshToken();
    const access = await getAccessToken().catch(() => null);
    if (access) {
      // best effort: revoke both tokens server-side
      await fetch(`${API_URL}/auth/logout`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${access}` },
        body: JSON.stringify({ refresh_token: refresh }),
      }).catch(() => undefined);
    }
    endSession();
    router.replace("/login");
  }, [endSession, router]);

  const value = useMemo<AuthState>(() => {
    const perms = new Set(user?.permissions ?? []);
    return {
      user,
      status,
      login,
      logout,
      refreshUser,
      can: (...required) => required.every((p) => perms.has(p)),
      isConsoleUser: perms.has(CONSOLE_PERMISSION),
    };
  }, [user, status, login, logout, refreshUser]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
