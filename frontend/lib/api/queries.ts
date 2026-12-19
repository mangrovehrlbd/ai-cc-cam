"use client";

/** Shared lookup queries used by many pages (cached and invalidated by the live feed). */
import { useQuery } from "@tanstack/react-query";
import { api } from "./client";
import type { Camera, Department, Employee, Page, Zone } from "./types";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";

export function useZones(includeInactive = false) {
  const { can } = useAuth();
  return useQuery({
    queryKey: ["zones", { includeInactive }],
    queryFn: () => api<Zone[]>("/zones", { query: { include_inactive: includeInactive } }),
    enabled: can(P.ZONES_READ),
    staleTime: 5 * 60_000,
  });
}

export function useDepartments() {
  const { can } = useAuth();
  return useQuery({
    queryKey: ["departments"],
    queryFn: () => api<Department[]>("/departments"),
    enabled: can(P.DEPARTMENTS_READ),
    staleTime: 5 * 60_000,
  });
}

export function useAllCameras() {
  const { can } = useAuth();
  return useQuery({
    queryKey: ["cameras", "all"],
    queryFn: () => api<Page<Camera>>("/cameras", { query: { page_size: 200 } }).then((p) => p.items),
    enabled: can(P.CAMERAS_READ),
  });
}

export function useEmployeeSearch(q: string) {
  const { can } = useAuth();
  return useQuery({
    queryKey: ["employees", "search", q],
    queryFn: () => api<Page<Employee>>("/employees", { query: { q: q || undefined, page_size: 20 } }).then((p) => p.items),
    enabled: can(P.EMPLOYEES_READ),
    staleTime: 60_000,
  });
}

export function useEmployee(id: string | undefined) {
  return useQuery({
    queryKey: ["employees", id],
    queryFn: () => api<Employee>(`/employees/${id}`),
    enabled: !!id,
  });
}
