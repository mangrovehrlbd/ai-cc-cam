"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useLayoutEffect, useState } from "react";
import { LogOut, Menu, UserRound } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { useAuth } from "@/lib/auth/auth-provider";
import { useLiveFeed } from "@/lib/live/live-feed";
import { cn } from "@/lib/utils";
import { Logo } from "./full-page-loader";
import { NAV_GROUPS } from "./nav";

function NavLinks({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const { can } = useAuth();
  return (
    <nav className="flex flex-col gap-5" aria-label="Main">
      {NAV_GROUPS.map((group) => {
        const items = group.items.filter((i) => can(i.perm));
        if (!items.length) return null;
        return (
          <div key={group.label}>
            <p className="px-2 pb-1 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">{group.label}</p>
            <ul className="flex flex-col gap-0.5">
              {items.map(({ href, label, icon: Icon }) => {
                const active = pathname === href || pathname.startsWith(`${href}/`);
                return (
                  <li key={href}>
                    <Link
                      href={href}
                      onNavigate={onNavigate}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "relative flex items-center gap-2.5 rounded-sm px-2 py-1.5 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground",
                        active && "bg-muted font-medium text-foreground",
                      )}
                    >
                      {active && <span className="absolute inset-y-1 left-0 w-0.5 rounded-full bg-brand" aria-hidden />}
                      <Icon className="size-4" />
                      {label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
    </nav>
  );
}

function LiveIndicator() {
  const { status } = useLiveFeed();
  const label = status === "live" ? "Live" : status === "connecting" ? "Connecting" : "Offline";
  return (
    <span
      className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
      title={status === "live" ? "Receiving real-time updates" : "Real-time updates unavailable; data refreshes on reload"}
    >
      <span
        className={cn(
          "size-2 rounded-full",
          status === "live" ? "bg-success" : status === "connecting" ? "bg-warning animate-pulse" : "bg-brand",
        )}
      />
      {label}
    </span>
  );
}

function UserMenu() {
  const { user, logout, can } = useAuth();
  const [open, setOpen] = useState(false);
  useLayoutEffect(() => () => setOpen(false), []);
  if (!user) return null;
  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="sm" className="gap-2">
          <span className="flex size-6 items-center justify-center rounded-full bg-foreground text-[11px] font-medium text-background">
            {user.full_name.slice(0, 1).toUpperCase()}
          </span>
          <span className="hidden max-w-32 truncate sm:inline">{user.full_name}</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuLabel className="font-normal">
          <p className="truncate text-sm font-medium">{user.full_name}</p>
          <p className="truncate text-xs text-muted-foreground">
            {user.email} · {user.role}
          </p>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        {can("settings:read") && (
          <DropdownMenuItem asChild>
            <Link href="/settings?tab=profile">
              <UserRound /> Profile
            </Link>
          </DropdownMenuItem>
        )}
        {user.employee_id && (
          <DropdownMenuItem asChild>
            <Link href="/employee-portal">
              <UserRound /> My employee portal
            </Link>
          </DropdownMenuItem>
        )}
        <DropdownMenuItem onClick={() => logout()}>
          <LogOut /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function ConsoleShell({ children }: { children: React.ReactNode }) {
  const [mobileOpen, setMobileOpen] = useState(false);
  return (
    <div className="min-h-svh lg:grid lg:grid-cols-[232px_1fr]">
      <aside className="sticky top-0 hidden h-svh flex-col gap-6 border-r bg-background px-3 py-4 lg:flex">
        <Logo />
        <div className="flex-1 overflow-y-auto">
          <NavLinks />
        </div>
      </aside>
      <div className="flex min-w-0 flex-col">
        <header className="sticky top-0 z-30 flex h-12 items-center justify-between gap-3 border-b bg-background/95 px-4 backdrop-blur">
          <div className="flex items-center gap-2 lg:hidden">
            <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
              <SheetTrigger asChild>
                <Button variant="ghost" size="icon-sm" aria-label="Open navigation">
                  <Menu />
                </Button>
              </SheetTrigger>
              <SheetContent side="left" className="w-64 gap-6 px-3 py-4">
                <SheetTitle className="sr-only">Navigation</SheetTitle>
                <Logo />
                <NavLinks onNavigate={() => setMobileOpen(false)} />
              </SheetContent>
            </Sheet>
            <Logo compact />
          </div>
          <div className="hidden lg:block" />
          <div className="flex items-center gap-3">
            <LiveIndicator />
            <UserMenu />
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1400px] flex-1 space-y-5 p-4 md:p-6">{children}</main>
      </div>
    </div>
  );
}
