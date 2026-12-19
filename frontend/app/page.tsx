"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth/auth-provider";
import { FullPageLoader } from "@/components/layout/full-page-loader";

/** Sends each user to the right area: console for staff with dashboard access, portal otherwise. */
export default function Home() {
  const { status, isConsoleUser } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (status === "anonymous") router.replace("/login");
    else if (status === "authenticated") router.replace(isConsoleUser ? "/dashboard" : "/employee-portal");
  }, [status, isConsoleUser, router]);
  return <FullPageLoader />;
}
