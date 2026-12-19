"use client";

import { useEffect, useState } from "react";
import { useMutation, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { toast } from "sonner";
import { apiBlob, errorMessage } from "@/lib/api/client";

/** Loads an authenticated image (e.g. employee photo) as an object URL. */
export function useAuthedImage(path: string | null, version?: string | number) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!path) return;
    let objectUrl: string | null = null;
    let cancelled = false;
    apiBlob(path)
      .then(({ blob }) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => !cancelled && setUrl(null));
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      setUrl(null);
    };
  }, [path, version]);
  return path ? url : null;
}

/** Mutation with toast feedback and cache invalidation. */
export function useAction<TVars, TResult = unknown>(
  fn: (vars: TVars) => Promise<TResult>,
  {
    success,
    invalidate = [],
    onSuccess,
  }: { success?: string; invalidate?: QueryKey[]; onSuccess?: (r: TResult, v: TVars) => void } = {},
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (result, vars) => {
      invalidate.forEach((queryKey) => qc.invalidateQueries({ queryKey }));
      if (success) toast.success(success);
      onSuccess?.(result, vars);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

/** Removes empty strings so optional fields are sent as null/omitted, as the backend expects. */
export function nullifyEmpty<T extends Record<string, unknown>>(values: T): T {
  return Object.fromEntries(Object.entries(values).map(([k, v]) => [k, v === "" ? null : v])) as T;
}
