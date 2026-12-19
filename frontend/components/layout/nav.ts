import {
  Bell,
  BarChart3,
  Camera,
  ClipboardList,
  LayoutDashboard,
  MapPin,
  MonitorPlay,
  Route,
  Settings,
  Users,
} from "lucide-react";
import { P, type Permission } from "@/lib/auth/permissions";

export type NavItem = { href: string; label: string; icon: React.ComponentType<{ className?: string }>; perm: Permission };

export const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: "Monitoring",
    items: [
      { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard, perm: P.DASHBOARD_READ },
      { href: "/live-monitoring", label: "Live monitoring", icon: MonitorPlay, perm: P.CAMERAS_READ },
      { href: "/movement-logs", label: "Movement logs", icon: Route, perm: P.EVENTS_READ },
      { href: "/outside-activities", label: "Outside activities", icon: ClipboardList, perm: P.SUBMISSIONS_READ },
      { href: "/alerts", label: "Alerts", icon: Bell, perm: P.ALERTS_READ },
    ],
  },
  {
    label: "Management",
    items: [
      { href: "/employees", label: "Employees", icon: Users, perm: P.EMPLOYEES_READ },
      { href: "/cameras", label: "Cameras", icon: Camera, perm: P.CAMERAS_READ },
      { href: "/zones", label: "Zones", icon: MapPin, perm: P.ZONES_READ },
      { href: "/reports", label: "Reports", icon: BarChart3, perm: P.REPORTS_READ },
      { href: "/settings", label: "Settings", icon: Settings, perm: P.SETTINGS_READ },
    ],
  },
];
